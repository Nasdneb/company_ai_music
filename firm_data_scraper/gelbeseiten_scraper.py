import logging
import time
import base64
import re
import os
import random
import requests
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright
from extension import proxies
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock
import boto3
import json
import hashlib
from fake_useragent import UserAgent
from models.customer_info import CustomerInfo
import unicodedata
import email_filter
import argparse
import gc
from multiprocessing import Pool, cpu_count
from playwright.sync_api import sync_playwright


# Logger einrichten
logging.basicConfig(
    format="%(asctime)s - PID: %(process)d - %(levelname)s - %(message)s",
    level=logging.INFO,
)


def normalize_industry_name(industry):
    logging.debug("Normalizing industry name.")
    normalized = (
        unicodedata.normalize("NFKD", industry)
        .encode("ascii", "ignore")
        .decode("utf-8")
    )
    return normalized.replace(" ", "_")


# Pfad zur Konfigurationsdatei
config_path = os.path.join("firm_data_scraper", "config.json")

# Konfiguration laden
try:
    with open(config_path) as config_file:
        config = json.load(config_file)
    logging.info("Configuration loaded successfully.")
except FileNotFoundError:
    logging.error(f"Configuration file not found at {config_path}. Exiting.")
    exit(1)

# DynamoDB Client
dynamodb = boto3.resource("dynamodb", region_name="eu-north-1")
table = dynamodb.Table(config["dynamodb_table_name"])

MAX_THREADS = config["max_threads"]
WAIT_TIMEOUT = config["wait_timeout"]
UNWANTED_EMAIL_KEYWORDS = config["unwanted_email_keywords"]
PROXY_CONFIG = config["proxy_config"]
DEBUG = config.get("debug", False)
INDUSTRIES = config.get("industries")
EXCLUDED_FRANCHISES = config["excluded_franchises"]
REVIEW_MODE = config["review_mode"]

# Basisverzeichnis für die Fortschrittsdateien
progress_dir = config.get("progress_filepath")
os.makedirs(progress_dir, exist_ok=True)
progress_lock = Lock()


def get_progress_file_path(industry):
    """Gibt den Pfad zur Fortschrittsdatei zurück, basierend auf der Industrie und ob der Bewertungsmodus aktiv ist."""
    normalized_industry = normalize_industry_name(industry)
    if REVIEW_MODE:
        normalized_industry += "_review"
    return os.path.join(progress_dir, f"progress_{normalized_industry}.json")


def load_progress(industry):
    """Lädt den Fortschritt aus einer JSON-Datei basierend auf der Industrie und dem Bewertungsmodus."""
    progress_file = get_progress_file_path(industry)
    if os.path.exists(progress_file):
        with open(progress_file, "r") as file:
            progress = json.load(file)
    else:
        progress = {"entry_count": 0, "last_loaded_page": 0}
        save_progress(industry, progress)
    progress["industry"] = industry
    return progress


def save_progress(industry, progress):
    """Speichert den aktuellen Fortschritt in einer JSON-Datei."""
    progress_file = get_progress_file_path(industry)
    with progress_lock:
        with open(progress_file, "w") as file:
            json.dump(progress, file, indent=4)
            mode = "review" if REVIEW_MODE else "standard"
            logging.info(
                f"Progress saved for {industry} ({mode} mode): {progress['entry_count']} entries, {progress['last_loaded_page']} pages"
            )


def update_progress(progress, entries_increment, page_increment, industry):
    """Aktualisiert den Fortschritt und speichert ihn ab."""
    progress["entry_count"] += entries_increment
    progress["last_loaded_page"] += page_increment
    if page_increment > 0:
        save_progress(industry, progress)


def initialize_browser():
    logging.info("Initializing Playwright browser.")
    playwright = sync_playwright().start()
    browser_args = [
        "--disable-blink-features=AutomationControlled",
        "--disable-gpu",
        "--disable-cache",
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--disable-images",
        "--disable-features=OptimizationGuideModelDownloading,OptimizationHintsFetching,OptimizationTargetPrediction,OptimizationHints",
    ]

    # Additional anti-detection options
    browser = playwright.chromium.launch(
        headless=False,
        args=browser_args,
        proxy=(
            {
                "server": f"https://{PROXY_CONFIG['endpoint']}:{PROXY_CONFIG['port']}",
                "username": PROXY_CONFIG["username"],
                "password": PROXY_CONFIG["password"],
            }
        ),
    )
    context = browser.new_context(user_agent=UserAgent().random)
    logging.info("Playwright browser initialized successfully.")
    return playwright, browser, context


def normalize_string(s):
    """Entfernt Sonderzeichen und Leerzeichen und konvertiert den String zu Kleinbuchstaben."""
    return re.sub(r"\W+", "", s).lower()


import re


def normalize_string(s):
    """Entfernt alle nicht-alphanumerischen Zeichen (außer Leerzeichen) und konvertiert in Kleinbuchstaben."""
    return re.sub(r"[^\w\s]", "", s).lower()


def should_exclude_company(company_title, industry):
    """Überprüft, ob der Firmenname zu den ausgeschlossenen Franchises in der angegebenen Industrie gehört."""

    # Normalisieren des Firmennamens und auf Kleinbuchstaben setzen
    normalized_company_title = normalize_string(company_title)

    # Prüfen, ob der Firmenname einem der ausgeschlossenen Franchise-Namen entspricht
    for franchise in EXCLUDED_FRANCHISES:
        normalized_franchise = normalize_string(franchise)

        # Verwende Wortgrenzen, um sicherzustellen, dass nur ganze Wörter verglichen werden
        if re.search(rf"\b{normalized_franchise}\b", normalized_company_title):
            logging.info(f"Excluded company: {company_title} (Industry: {industry})")
            return True

    # Keine Übereinstimmung, Firma wird nicht ausgeschlossen
    return False


def extract_new_company_urls(page, visited_urls, industry):
    try:
        # Warte auf das Laden der Einträge
        page.wait_for_selector(
            "article.mod-Treffer", timeout=WAIT_TIMEOUT * 1000
        )  # 10 Sekunden Timeout

        new_entries = page.query_selector_all("article.mod-Treffer")
        logging.info(f"{len(new_entries)} entries loaded")

        new_company_urls = []
        for element in new_entries:
            try:
                # Den Firmennamen aus dem aktuellen Element extrahieren
                company_title = (
                    element.query_selector("h2.mod-Treffer__name").inner_text().strip()
                )

                # Prüfung, ob das Unternehmen ausgeschlossen werden soll
                if should_exclude_company(company_title, industry):
                    logging.info(
                        f"Excluded company: {company_title} (Industry: {industry})"
                    )
                    continue  # Überspringe dieses Unternehmen und fahre mit dem nächsten fort

                website_button_element = element.query_selector(
                    "span.mod-WebseiteKompakt__text"
                )
                if website_button_element:
                    encoded_url = website_button_element.get_attribute(
                        "data-webseiteLink"
                    )
                    if encoded_url:
                        website_url = base64.b64decode(encoded_url).decode("utf-8")
                        if website_url not in visited_urls:
                            new_company_urls.append((website_url, company_title))
                            visited_urls.add(website_url)
                            logging.info(
                                f"New URL found: {website_url} - {company_title}"
                            )
                        else:
                            logging.info("found already visited website")

            except Exception as e:
                logging.error(
                    f"Unexpected error processing entry: {str(e)}", exc_info=True
                )
        return new_company_urls, len(new_entries)
    except Exception as e:
        logging.error(f"Unexpected error extracting new URLs: {str(e)}", exc_info=True)
        return [], 0


def remove_all_processed_entries(page):
    try:
        page.evaluate(
            """
            // Entferne die alten Treffer aus dem DOM
            document.querySelectorAll('article.mod-Treffer').forEach(element => element.remove());
            
            // Erzwinge die Garbage Collection (in unterstützten Umgebungen)
            if (window.gc) {
                window.gc();
            }
        """
        )
        logging.info("All processed entries removed from the DOM.")
    except Exception as e:
        logging.error(f"Error removing processed entries: {e}", exc_info=True)


def load_more_entries(page):
    try:
        remove_all_processed_entries(page)
        gc.collect()

        load_more_button = page.query_selector("#mod-LoadMore--button")
        load_more_button.click()
        logging.info("Loaded more entries.")
        time.sleep(random.uniform(0, 1))
        return True
    except Exception as e:
        logging.error(f"Error clicking 'Load More' button: {e}", exc_info=True)
        return False


def find_email_on_page(page_source):
    EMAIL_REGEX = (
        r"[a-zA-Z0-9._%+-]+(?:@|\(at\)|\[at\]|\s+at\s+)[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"
    )
    emails = re.findall(EMAIL_REGEX, page_source, re.IGNORECASE)
    cleaned_emails = [
        clean_email(email) for email in emails if "@" in clean_email(email)
    ]

    # Verwende die Funktion aus dem Modul, um valide E-Mails zu filtern
    valid_emails = [
        email for email in cleaned_emails if email_filter.is_email_filtered(email)
    ]

    return valid_emails[0] if valid_emails else None


def clean_email(email):
    email = re.sub(r"\s*\(at\)\s*", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\[at\]\s*", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\s+at\s+", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\(dot\)\s*", ".", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\[dot\]\s*", ".", email, flags=re.IGNORECASE)
    email = re.sub(r"\s+dot\s+", ".", email, flags=re.IGNORECASE)
    email = re.sub(r"^%20", "", email)  # Entfernt %20 am Anfang der E-Mail
    return email.strip()


def generate_company_id(url):
    return hashlib.md5(url.encode()).hexdigest()


def accept_cookies_if_present(page):
    logging.info("trying to close cookie banner")

    """Schließt das Cookie-Banner, falls es vorhanden ist."""
    try:
        # Wähle den Button zum Akzeptieren der Cookies (ID und Selektoren können variieren)
        cookie_accept_button = page.query_selector("a.cmpboxbtnyes")

        if cookie_accept_button:
            cookie_accept_button.click()
            logging.info("Cookie banner accepted.")
            # Warte, bis das Banner unsichtbar ist
            page.wait_for_selector("#cmpbox", state="hidden", timeout=5000)
            logging.info("Cookie banner closed.")
        else:
            logging.info("No cookie banner found.")

    except Exception as e:
        logging.error(f"Error while trying to accept cookies: {e}")


def visit_page_and_find_email(url, company_title, industry):

    company_id = generate_company_id(url)
    response = table.get_item(Key={"company_id": company_id})
    if "Item" in response:
        logging.info(f"Company already exists: {company_title}")
        return

    try:
        # Fetch the page source using requests
        response = requests.get(
            url,
            headers={"User-Agent": UserAgent().random},
            timeout=WAIT_TIMEOUT,
            allow_redirects=True,
        )

        email = find_email_on_page(response.text)

        # Attempt to visit subpages if no email found on main page
        if not email:
            subpages = ["impressum", "impressum.html", "kontakt", "kontakt.html"]
            for subpage in subpages:
                subpage_url = f"{url.rstrip('/')}/{subpage}"
                try:
                    sub_response = requests.get(
                        subpage_url,
                        headers={"User-Agent": UserAgent().random},
                        timeout=WAIT_TIMEOUT,
                    )
                    logging.info(f"Visiting subpage: {subpage_url}")
                    email = find_email_on_page(sub_response.text)
                    if email:
                        break
                except requests.RequestException as e:
                    logging.error(f"Error visiting subpage {subpage_url}: {e}")

        if email:
            logging.info(f"Email found for {company_title}: {email}")
            check_and_store_email(email, company_title, industry, url)
        else:
            logging.info(f"No email address found for: {company_title}")

    except requests.RequestException as e:
        logging.error(f"Error visiting website {url}: {e}")


def get_base_name(url):
    """Extracts the base name from the domain, removing 'www.' and TLD."""
    parsed_url = urlparse(url)
    domain = parsed_url.netloc.replace("www.", "")  # Remove 'www.' if present
    # Split domain by dots and take only the relevant part (base name)
    parts = domain.split(".")
    base_name = parts[0] if parts else domain
    return base_name


def is_acceptable_redirect(initial_url, current_url):
    """Checks if the redirect is acceptable based on base name presence."""
    initial_base_name = get_base_name(initial_url)
    current_base_name = get_base_name(current_url)
    return initial_base_name in current_base_name  # Check if base name is still present


def process_company_page(page, url, company_title, industry):
    try:
        # Try visiting the main URL
        page.goto(url)
        logging.info(f"Visiting company website: {url}")

        # Check if the redirect is acceptable
        if not is_acceptable_redirect(url, page.url):
            logging.warning(
                f"Redirected from {url} to {page.url}. Base name changed significantly. Skipping."
            )
            return  # Skip further processing if redirected to an unacceptable domain

        email = find_email_on_page(page.content())

        if not email:
            subpages = ["impressum", "impressum.html", "kontakt", "kontakt.html"]
            for subpage in subpages:
                subpage_url = f"{url.rstrip('/')}/{subpage}"
                try:
                    page.goto(subpage_url)
                    logging.info(f"Visiting subpage: {subpage_url}")
                    email = find_email_on_page(page.content())
                    if email:
                        break
                except Exception as e:
                    logging.error(
                        f"Error visiting subpage {subpage_url}: {e}", exc_info=True
                    )
                    continue

        if email:
            logging.info(f"Email found for {company_title}: {email}")
            return email, company_title, industry, url
        else:
            return None

    except Exception as e:
        logging.error(f"Error visiting website {url}: {e}", exc_info=True)
        return None


def check_and_store_email(email, company_title, industry, url):
    company_id = generate_company_id(url)
    customer = CustomerInfo(company_id, email, company_title, industry, url)
    customer.save_to_dynamodb()


def simulate_human_behavior(page):
    page.mouse.move(random.randint(0, 100), random.randint(0, 100))
    for _ in range(random.randint(1, 3)):
        page.keyboard.press("PageDown")
        time.sleep(random.uniform(0, 1))


def stealth_mode(page):
    logging.info("applying stealth mode")
    # Setze zusätzliche Header für eine realistischere Anfrage
    page.set_extra_http_headers(
        {"Accept-Language": "en-US,en;q=0.9", "Referer": "https://www.google.com/"}
    )

    # Wende manuelle Stealth-Techniken an
    page.evaluate(
        """
        // WebDriver verschleiern
        Object.defineProperty(navigator, 'webdriver', { get: () => undefined });

        // Simuliere einige Plugins
        Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3] });
        Object.defineProperty(navigator, 'mimeTypes', { get: () => [1, 2, 3] });

        // Setze Sprachen
        Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });

        // WebGL-Manipulation - sicheres Überschreiben von getParameter
        const getWebGLContext = (canvas) => {
            return canvas.getContext('webgl') || canvas.getContext('experimental-webgl');
        };
        
        const getParameter = WebGLRenderingContext.prototype.getParameter;
        WebGLRenderingContext.prototype.getParameter = function(parameter) {
            const context = getWebGLContext(document.createElement('canvas'));
            if (parameter === 37445) return 'Intel Inc.';  // UNMASKED_VENDOR_WEBGL
            if (parameter === 37446) return 'Intel Iris OpenGL Engine';  // UNMASKED_RENDERER_WEBGL
            return getParameter.call(context, parameter);
        };
    """
    )


def click_review_button(page):
    try:
        # Warte auf das Vorhandensein des "Bewertung"-Buttons
        review_button = page.wait_for_selector(
            "label[for='pille_bewertung']", timeout=WAIT_TIMEOUT * 1000
        )

        # Klicke auf den "Bewertung"-Button
        review_button.click()
        logging.info("Clicked on the 'Bewertung' button.")

        # Warte darauf, dass die Seite die gefilterten Ergebnisse lädt
        page.wait_for_load_state("networkidle", timeout=WAIT_TIMEOUT * 1000)
        logging.info("'Bewertung' filter applied successfully.")
    except Exception as e:
        logging.error(f"Error clicking 'Bewertung' button: {e}", exc_info=True)


def scrape_industry(industry):
    logging.info("entered scrape industry")
    progress = load_progress(industry)
    entry_count = progress["entry_count"]
    last_loaded_page = progress["last_loaded_page"]

    playwright, browser, context = initialize_browser()

    page = context.new_page()
    stealth_mode(page)

    visited_urls = set()

    try:
        page.goto(f"https://www.gelbeseiten.de/suche/{industry}")
        logging.info(f"Started scraping industry: {industry} from entry {entry_count}")
        accept_cookies_if_present(page)

        # Klicke auf den "Bewertung"-Button
        click_review_button(page)

        """
        if last_loaded_page > 0:
            logging.info("progress detected, jump to last entry")

            for i in range(last_loaded_page):
                success = load_more_entries(page)
                logging.info(
                    f"Loading more entries for {industry}: {i+1}/{last_loaded_page}"
                )
                if not success:
                    logging.warning(f"Failed to load entries at page {i+1}. Stopping.")
                    break
        """

        with ThreadPoolExecutor(max_workers=MAX_THREADS) as executor:
            while True:
                simulate_human_behavior(page)
                new_company_urls, entry_count = extract_new_company_urls(
                    page, visited_urls, industry
                )
                update_progress(progress, entry_count, 0, industry)
                if new_company_urls:
                    logging.info(
                        f"Found {len(new_company_urls)} new URLs for {industry}."
                    )
                    futures = [
                        executor.submit(visit_page_and_find_email, url, title, industry)
                        for url, title in new_company_urls
                    ]
                    for future in as_completed(futures):
                        try:
                            future.result()
                        except Exception as exc:
                            logging.error(
                                f"Error processing company: {exc}", exc_info=True
                            )

                logging.info("URLs processed. Attempting to load more entries.")
                more_entries = load_more_entries(page)
                if more_entries:
                    update_progress(progress, 0, 1, industry)
                    page.context.clear_cookies()
                    page.evaluate("window.localStorage.clear();")
                else:
                    logging.info(f"No more entries available for {industry}.")
                    break
    finally:
        logging.debug(f"Closing Playwright browser after scraping industry {industry}")
        context.close()
        browser.close()
        playwright.stop()
        save_progress(industry, progress)


def scrape_industry_wrapper(industry):
    """Wrapper function for multiprocessing to handle each industry."""
    try:
        logging.info(f"Starting scraping for industry: {industry}")
        scrape_industry(industry)
    except Exception as e:
        logging.error(
            f"Error during scraping for industry {industry}: {e}", exc_info=True
        )
    finally:
        logging.info(f"Scraping process completed for industry: {industry}")


def main():
    # Argumente für die Branchen, die gescrapt werden sollen
    parser = argparse.ArgumentParser(description="Scrape data for given industries.")
    parser.add_argument(
        "industries",
        type=str,
        nargs="+",  # Akzeptiere mehrere Branchen als Argumente
        help="List of industries to scrape",
    )
    args = parser.parse_args()

    # Verwendet die Branchen, die als Kommandozeilenargumente übergeben wurden
    industries = args.industries

    # Bestimmt die Anzahl der Prozesse basierend auf den verfügbaren CPU-Kernen
    num_processes = min(len(industries), cpu_count())

    if DEBUG:
        scrape_industry_wrapper(industries[0])
    else:
        logging.info(
            f"Starting multiprocessing scraping for industries: {', '.join(industries)}"
        )

        with Pool(processes=num_processes) as pool:
            # Starte jeden Prozess zufällig verzögert
            for industry in industries:
                # Füge eine zufällige Verzögerung von 30 bis 60 Sekunden ein
                delay = random.uniform(30, 60)
                logging.info(
                    f"Waiting for {delay:.2f} seconds before starting scraping for {industry}."
                )
                time.sleep(delay)

                # Starte den Scraping-Prozess für die Branche
                pool.apply_async(scrape_industry_wrapper, (industry,))

            # Warte auf das Ende aller Prozesse
            pool.close()
            pool.join()

    logging.info("All industries have been processed.")


if __name__ == "__main__":
    main()

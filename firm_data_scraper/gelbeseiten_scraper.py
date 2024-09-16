import logging
import time
import base64
import re
import os
import random
import requests
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import WebDriverException
from webdriver_manager.chrome import ChromeDriverManager
from extension import proxies
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading
import boto3
import json
import hashlib
from fake_useragent import UserAgent
from functools import partial
from models.customer_info import CustomerInfo
from threading import Lock
import unicodedata
import email_filter
import argparse
from selenium_stealth import stealth
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

# Logging-Konfiguration
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)


def normalize_industry_name(industry):
    # Entferne problematische Zeichen und normalisiere die Darstellung
    normalized = (
        unicodedata.normalize("NFKD", industry)
        .encode("ascii", "ignore")
        .decode("utf-8")
    )
    return normalized.replace(
        " ", "_"
    )  # Optional: Leerzeichen durch Unterstriche ersetzen


# Pfad zur Konfigurationsdatei
config_path = os.path.join("firm_data_scraper", "config.json")

# Konfiguration laden
with open(config_path) as config_file:
    config = json.load(config_file)

# DynamoDB Client
dynamodb = boto3.resource("dynamodb", region_name="eu-north-1")
table = dynamodb.Table(config["dynamodb_table_name"])

MAX_THREADS = config["max_threads"]
WAIT_TIMEOUT = config["wait_timeout"]
# INDUSTRIES = config["industries"]  # Nicht mehr benötigt
UNWANTED_EMAIL_KEYWORDS = config["unwanted_email_keywords"]
PROXY_CONFIG = config["proxy_config"]
DEBUG = config.get("debug", False)
EXCLUDED_FRANCHISES = config["excluded_franchises"]

# Basisverzeichnis für die Fortschrittsdateien
progress_dir = config.get("progress_filepath")
# Erstelle das Verzeichnis, falls es nicht existiert
os.makedirs(progress_dir, exist_ok=True)
# Pfad zur lokalen Fortschrittsdatei
progress_lock = Lock()


def get_instance_id():
    try:
        response = requests.get(
            "http://169.254.169.254/latest/meta-data/instance-id", timeout=2
        )
        return response.text
    except requests.RequestException:
        logging.error(
            "Fehler beim Abrufen der Instanz-ID. Läuft das Skript auf einer EC2-Instanz?"
        )
        return None


def stop_ec2_instance():
    instance_id = get_instance_id()
    if not instance_id:
        logging.warning(
            "Keine EC2-Instanz-ID gefunden. Die Instanz wird nicht gestoppt."
        )
        return


def get_progress_file_path(industry):
    # Verwende die normalisierte Version des Branchennamens für den Dateinamen
    normalized_industry = normalize_industry_name(industry)
    return os.path.join(progress_dir, f"progress_{normalized_industry}.json")


def load_progress(industry):
    progress_file = get_progress_file_path(industry)
    if os.path.exists(progress_file):
        with open(progress_file, "r") as file:
            progress = json.load(file)
    else:
        # Initialisierung der Fortschrittsdaten, falls die Datei nicht existiert
        progress = {"entry_count": 0, "last_loaded_page": 0}
        save_progress(industry, progress)  # Erstelle die Datei mit den initialen Werten
    progress["industry"] = industry  # Sicherstellen, dass der Schlüssel gesetzt ist
    return progress


def save_progress(industry, progress):
    progress_file = get_progress_file_path(industry)
    with progress_lock:  # Lock für thread-sicheren Zugriff innerhalb eines Prozesses
        with open(progress_file, "w") as file:
            json.dump(progress, file, indent=4)
            logging.info(
                f"Fortschritt für {industry} gespeichert: {progress['entry_count']} Einträge, {progress['last_loaded_page']} Seiten"
            )


def update_progress(progress, entries_increment, page_increment):
    progress["entry_count"] += entries_increment
    progress["last_loaded_page"] += page_increment

    # Speichere den Fortschritt regelmäßig, z.B. nach jeder 10. Verarbeitung
    if progress["entry_count"] % 10 == 0:
        save_progress(progress["industry"], progress)


def initialize_driver(use_proxy=False):
    chrome_options = webdriver.ChromeOptions()
    proxies_extension = None  # Initialisierung der Variable

    if use_proxy:
        proxies_extension = proxies(
            PROXY_CONFIG["username"],
            PROXY_CONFIG["password"],
            PROXY_CONFIG["endpoint"],
            PROXY_CONFIG["port"],
        )

        # Überprüfen, ob die Erweiterung erfolgreich erstellt wurde
        if proxies_extension and os.path.exists(proxies_extension):
            logging.info(f"Lade Proxy-Erweiterung: {proxies_extension}")
            chrome_options.add_extension(proxies_extension)
        else:
            logging.error(
                "Proxy-Erweiterung konnte nicht geladen werden. Überprüfen Sie die Proxy-Konfiguration."
            )
            return None  # Frühzeitiges Beenden, falls die Erweiterung nicht geladen werden kann

        # Generate a random User-Agent using fake-useragent
    ua = UserAgent()
    user_agent = ua.random
    chrome_options.add_argument(f"user-agent={user_agent}")

    # Additional options to avoid detection
    chrome_options.add_argument("--disable-blink-features=AutomationControlled")
    chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
    chrome_options.add_experimental_option("useAutomationExtension", False)

    chrome_options.add_argument("referer=https://www.google.com/")
    chrome_options.add_argument("--headless=new")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_experimental_option(
        "prefs", {"profile.managed_default_content_settings.images": 2}
    )

    # Deaktiviere die Optimierungs-Features
    chrome_options.add_argument(
        "--disable-features=OptimizationGuideModelDownloading,OptimizationHintsFetching,OptimizationTargetPrediction,OptimizationHints"
    )

    try:
        driver = webdriver.Chrome(
            service=Service(ChromeDriverManager().install()), options=chrome_options
        )
        driver.set_window_size(1080, 800)  # set the size of the window
        # Apply Selenium Stealth settings specific for a German profile
        stealth(
            driver,
            languages=["de-DE", "de"],
            vendor="Google Inc.",
            platform="Win64",  # Common platform for Windows users in Germany
            webgl_vendor="Intel Inc.",
            renderer="Intel Iris OpenGL Engine",
            fix_hairline=True,
        )
        return driver
    except Exception as e:
        logging.error(f"Fehler beim Initialisieren des ChromeDrivers: {e}")
        return None


# Function to simulate human-like behavior with random waits between 1 to 2 seconds
def simulate_human_behavior(driver):

    # Simulate mouse movement
    element = driver.find_element(By.TAG_NAME, "body")
    action = ActionChains(driver)
    action.move_to_element_with_offset(
        element, random.randint(0, 100), random.randint(0, 100)
    ).perform()

    # Simulate scrolling with random delays
    for _ in range(random.randint(1, 3)):
        driver.find_element(By.TAG_NAME, "body").send_keys(Keys.PAGE_DOWN)
        time.sleep(random.uniform(0, 1))


def should_exclude_company(company_title, industry):
    """
    Prüft, ob ein Unternehmen ausgeschlossen werden soll basierend auf der Franchise-Liste.
    """
    excluded_companies = EXCLUDED_FRANCHISES.get(industry.lower(), [])
    return any(
        franchise.lower() in company_title.lower() for franchise in excluded_companies
    )


def extract_new_company_urls(driver, visited_urls, last_entry_count):
    try:
        WebDriverWait(driver, 10).until(
            EC.presence_of_element_located(
                (
                    By.CSS_SELECTOR,
                    f"article.mod-Treffer:nth-child({last_entry_count + 1})",
                )
            )
        )
        new_entries = driver.find_elements(
            By.CSS_SELECTOR, f"article.mod-Treffer:nth-child(n+{last_entry_count + 1})"
        )

        new_company_urls = []
        for element in new_entries:
            try:
                website_button_element = element.find_elements(
                    By.CSS_SELECTOR, "span.mod-WebseiteKompakt__text"
                )
                if website_button_element:
                    encoded_url = website_button_element[0].get_attribute(
                        "data-webseiteLink"
                    )
                    if encoded_url:
                        website_url = base64.b64decode(encoded_url).decode("utf-8")
                        if website_url not in visited_urls:
                            company_title = element.find_element(
                                By.CSS_SELECTOR, "h2.mod-Treffer__name"
                            ).text.strip()
                            new_company_urls.append((website_url, company_title))
                            visited_urls.add(website_url)
                            logging.info(
                                f"Neue URL gefunden: {website_url} - {company_title}"
                            )
            except Exception as e:
                logging.error(
                    f"Fehler bei der Verarbeitung des Eintrags: {str(e)}", exc_info=True
                )
        return new_company_urls, last_entry_count + len(new_entries)
    except Exception as e:
        logging.error(f"Fehler beim Extrahieren neuer URLs: {str(e)}")
        return [], last_entry_count


def load_more_entries(driver):
    try:
        load_more_button = WebDriverWait(driver, WAIT_TIMEOUT).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, "#mod-LoadMore--button"))
        )
        driver.execute_script("arguments[0].click();", load_more_button)
        logging.info("Weitere Einträge geladen.")
        time.sleep(random.uniform(1, 2))
        return True
    except Exception:
        logging.info(
            "Keine weiteren Einträge zu laden oder Fehler beim Klicken auf 'Mehr anzeigen'. Beende die Suche für diese Branche."
        )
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


# Angepasste clean_email Funktion
def clean_email(email):
    email = re.sub(r"\s*\(at\)\s*", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\[at\]\s*", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\s+at\s+", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\(dot\)\s*", ".", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\[dot\]\s*", ".", email, flags=re.IGNORECASE)
    email = re.sub(r"\s+dot\s+", ".", email, flags=re.IGNORECASE)
    email = re.sub(r"^%20", "", email)  # Entfernt %20 am Anfang der E-Mail
    return email.strip()


def validate_email(email):
    VALID_EMAIL_REGEX = r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$"
    return re.match(VALID_EMAIL_REGEX, email) is not None


def contains_unwanted_keywords(email):
    local_part = email.split("@")[0].lower()
    return any(keyword in local_part for keyword in UNWANTED_EMAIL_KEYWORDS)


def generate_company_id(url):
    """
    Erzeugt eine eindeutige company_id basierend auf der URL.
    """
    return hashlib.md5(url.encode()).hexdigest()


def visit_page_and_find_email(url, company_title, industry):
    # Ausschlussprüfung basierend auf Franchise-Liste

    if should_exclude_company(company_title, industry):
        logging.info(
            f"Unternehmen ausgeschlossen: {company_title} (Branche: {industry})"
        )
        return

    # Testen ob es Firma schon gibt
    # Prüfe, ob die Firma bereits in der Tabelle existiert
    company_id = generate_company_id(url)
    response = table.get_item(Key={"company_id": company_id})
    if "Item" in response:
        logging.info(f"Firma bereits vorhanden: {company_title}")
        return

    driver = initialize_driver()  # Erstelle einen neuen Driver für jede Aufgabe
    try:
        driver.get(url)
        logging.info(f"Besuche Firmen-Website: {url}")
        WebDriverWait(driver, WAIT_TIMEOUT).until(
            EC.presence_of_element_located((By.TAG_NAME, "body"))
        )
        email = find_email_on_page(driver.page_source)

        if not email:
            subpages = [
                "impressum",
                "impressum.html",
                "kontakt",
                "kontakt.html",
            ]
            for subpage in subpages:
                subpage_url = f"{url.rstrip('/')}/{subpage}"
                driver.get(subpage_url)
                logging.info(f"Besuche Unterseite: {subpage_url}")
                WebDriverWait(driver, WAIT_TIMEOUT).until(
                    EC.presence_of_element_located((By.TAG_NAME, "body"))
                )
                email = find_email_on_page(driver.page_source)
                if email:
                    break

        if email:
            logging.info(f"E-Mail gefunden für {company_title}: {email}")
            check_and_store_email(email, company_title, industry, url)

        else:
            logging.info(f"Keine E-Mail-Adresse gefunden für: {company_title}")
    except WebDriverException as e:
        logging.error(f"Fehler beim Besuchen der Webseite {url}: {e}")
    finally:
        driver.quit()  # Schließe den Driver immer nach der Verwendung


def check_and_store_email(email, company_title, industry, url):
    # Generiere die company_id durch einen Hash der URL
    company_id = generate_company_id(url)

    # Erstelle ein neues CustomerInfo-Objekt
    customer = CustomerInfo(company_id, email, company_title, industry, url)

    # Speichere die Kundeninformationen in DynamoDB
    customer.save_to_dynamodb()


def scrape_industry(industry):
    # Fortschritt laden
    progress = load_progress(industry)
    entry_count = progress["entry_count"]
    last_loaded_page = progress["last_loaded_page"]

    visited_urls = set()

    # Initialisiere den Driver mit neuer Proxy-Einstellung
    driver = initialize_driver(use_proxy=True)

    try:
        driver.get(f"https://www.gelbeseiten.de/suche/{industry}")
        logging.info(
            f"Beginne mit dem Scrapen der Branche: {industry} ab Eintrag {entry_count}"
        )

        if last_loaded_page > 0:
            for i in range(last_loaded_page):
                load_more_entries(driver)
                logging.info(
                    f"Lade mehr Einträge für {industry}: {i+1}/{last_loaded_page}"
                )

        with ThreadPoolExecutor(max_workers=MAX_THREADS) as executor:
            while True:
                time.sleep(0.5)
                simulate_human_behavior(driver)
                new_company_urls, entry_count = extract_new_company_urls(
                    driver, visited_urls, entry_count
                )
                if new_company_urls and not DEBUG:
                    logging.info(
                        f"{len(new_company_urls)} neue URLs für {industry} gefunden."
                    )
                    futures = [
                        executor.submit(visit_page_and_find_email, url, title, industry)
                        for url, title in new_company_urls
                    ]
                    for future in as_completed(futures):
                        try:
                            future.result()
                            update_progress(progress, 1, 0)
                        except Exception as exc:
                            logging.error(
                                f"Fehler bei der Verarbeitung eines Unternehmens: {exc}"
                            )
                logging.info("urls abgearbeitet. versuche mehr einträge zu laden")
                more_entries = load_more_entries(driver)
                if more_entries:
                    update_progress(progress, 0, 1)
                else:
                    logging.info(f"Keine weiteren Einträge verfügbar für {industry}.")
                    break
    finally:
        driver.quit()
        # Speichern des Fortschritts vor dem Beenden
        save_progress(industry, progress)


def process_industry(industry):
    logging.info(f"Starting to scrape industry: {industry}")
    scrape_industry(industry)
    logging.info(f"Finished scraping industry: {industry}")


def main():
    parser = argparse.ArgumentParser(description="Scrape data for a given industry.")
    parser.add_argument("industry", type=str, help="Name of the industry to scrape")
    args = parser.parse_args()

    industry = args.industry

    logging.info(f"Starting scraping for industry: {industry}")

    try:
        if DEBUG:
            # Im Debug-Modus sequentiell ausführen
            process_industry(industry)
        else:
            # Im normalen Modus die Industrie verarbeiten
            process_industry(industry)
    except Exception as e:
        logging.error(f"Fehler während des Scrapings: {e}")
    finally:
        logging.info("Scraping-Prozess abgeschlossen.")
        if not DEBUG:
            stop_ec2_instance()


if __name__ == "__main__":
    main()

import logging
import time
import base64
import re
import os
import random
import requests
from urllib.parse import urlparse
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import WebDriverException, TimeoutException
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
from selenium.webdriver.common.keys import Keys
import concurrent.futures
from selenium.common.exceptions import (
    TimeoutException,
    WebDriverException,
    NoSuchElementException,
    StaleElementReferenceException,
)
from multiprocessing import Pool, cpu_count
import gc

gc.collect()


# Logging-Konfiguration
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)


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
EXCLUDED_FRANCHISES = config["excluded_franchises"]

# Basisverzeichnis für die Fortschrittsdateien
progress_dir = config.get("progress_filepath")
os.makedirs(progress_dir, exist_ok=True)
progress_lock = Lock()


def get_progress_file_path(industry):
    normalized_industry = normalize_industry_name(industry)
    return os.path.join(progress_dir, f"progress_{normalized_industry}.json")


def load_progress(industry):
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
    progress_file = get_progress_file_path(industry)
    with progress_lock:
        with open(progress_file, "w") as file:
            json.dump(progress, file, indent=4)
            logging.info(
                f"Progress saved for {industry}: {progress['entry_count']} entries, {progress['last_loaded_page']} pages"
            )


def update_progress(progress, entries_increment, page_increment):
    progress["entry_count"] += entries_increment
    progress["last_loaded_page"] += page_increment
    if progress["entry_count"] % 10 == 0:
        save_progress(progress["industry"], progress)


def initialize_driver(use_proxy=False):
    logging.info("Initializing WebDriver.")
    chrome_options = webdriver.ChromeOptions()

    proxies_extension = None

    if use_proxy:
        logging.debug("Using proxy configuration.")
        proxies_extension = proxies(
            PROXY_CONFIG["username"],
            PROXY_CONFIG["password"],
            PROXY_CONFIG["endpoint"],
            PROXY_CONFIG["port"],
        )

        if proxies_extension and os.path.exists(proxies_extension):
            logging.info(f"Loaded proxy extension: {proxies_extension}")
            chrome_options.add_extension(proxies_extension)
        else:
            logging.error("Failed to load proxy extension. Check proxy configuration.")
            return None

        ua = UserAgent()
        user_agent = ua.random
        chrome_options.add_argument(f"user-agent={user_agent}")

    # Additional anti-detection options
    chrome_options.add_argument("--disable-blink-features=AutomationControlled")
    chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
    chrome_options.add_experimental_option("useAutomationExtension", False)
    chrome_options.add_argument("referer=https://www.google.com/")
    chrome_options.add_argument("--headless=new")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--disable-cache")
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--disable-images")
    chrome_options.add_argument(
        "--disable-features=OptimizationGuideModelDownloading,OptimizationHintsFetching,OptimizationTargetPrediction,OptimizationHints"
    )
    chrome_options.add_experimental_option(
        "prefs", {"profile.managed_default_content_settings.images": 2}
    )

    try:
        driver = webdriver.Chrome(
            service=Service(ChromeDriverManager().install()), options=chrome_options
        )
        if use_proxy:
            driver.set_window_size(1080, 800)
            driver.set_page_load_timeout(10)  # Set a page load timeout of 10 seconds
            driver.delete_all_cookies()
            stealth(
                driver,
                languages=["de-DE", "de"],
                vendor="Google Inc.",
                platform="Win64",
                webgl_vendor="Intel Inc.",
                renderer="Intel Iris OpenGL Engine",
                fix_hairline=True,
            )
        logging.info("WebDriver initialized successfully.")
        return driver
    except Exception as e:
        logging.error(f"Error initializing WebDriver: {e}", exc_info=True)
        return None


def should_exclude_company(company_title, industry):
    excluded_companies = EXCLUDED_FRANCHISES.get(industry.lower(), [])
    return any(
        franchise.lower() in company_title.lower() for franchise in excluded_companies
    )


def extract_new_company_urls(driver, visited_urls, last_entry_count):
    try:
        # Wait explicitly for the entries to be loaded
        WebDriverWait(driver, WAIT_TIMEOUT).until(
            EC.presence_of_all_elements_located(
                (By.CSS_SELECTOR, "article.mod-Treffer")
            )
        )

        # Since old entries are deleted, we process all found entries as new
        new_entries = driver.find_elements(By.CSS_SELECTOR, "article.mod-Treffer")

        logging.info(f"{len(new_entries)} entries loaded")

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
                                f"New URL found: {website_url} - {company_title}"
                            )

            except (NoSuchElementException, StaleElementReferenceException) as e:
                logging.error(
                    f"Error processing entry element: {str(e)}", exc_info=True
                )
            except Exception as e:
                logging.error(
                    f"Unexpected error processing entry: {str(e)}", exc_info=True
                )

        return new_company_urls, last_entry_count + len(new_entries)
    except TimeoutException:
        logging.error(f"Timeout while waiting for new company entries to load.")
        return [], last_entry_count
    except WebDriverException as e:
        logging.error(f"WebDriver error extracting new URLs: {str(e)}", exc_info=True)
        return [], last_entry_count
    except Exception as e:
        logging.error(f"Unexpected error extracting new URLs: {str(e)}", exc_info=True)
        return [], last_entry_count


def remove_all_processed_entries(driver):
    try:
        # JavaScript to remove all entries from the DOM
        driver.execute_script(
            """
            let entries = document.querySelectorAll('article.mod-Treffer');
            entries.forEach(entry => entry.remove());
        """
        )
        logging.info("All processed entries removed from the DOM.")
    except WebDriverException as e:
        logging.error(f"Error removing processed entries: {e}", exc_info=True)


def load_more_entries(driver):
    try:
        remove_all_processed_entries(driver)
        gc.collect()

        load_more_button = WebDriverWait(driver, WAIT_TIMEOUT).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, "#mod-LoadMore--button"))
        )
        driver.execute_script("arguments[0].click();", load_more_button)
        logging.info("Loaded more entries.")
        time.sleep(random.uniform(1, 2))
        return True
    except TimeoutException:
        logging.info("No more entries to load or timeout occurred.")
        return False
    except WebDriverException as e:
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


def visit_page_and_find_email(url, company_title, industry):
    if should_exclude_company(company_title, industry):
        logging.info(f"Excluded company: {company_title} (Industry: {industry})")
        return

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

        """
        # Check if redirected to an acceptable URL
        if not is_acceptable_redirect(url, response.url):
            logging.warning(
                f"Redirected from {url} to {response.url}. Base name changed significantly. Skipping."
            )
            return
        """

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


def process_company_page(driver, url, company_title, industry):
    try:
        # Try visiting the main URL
        driver.get(url)
        logging.info(f"Visiting company website: {url}")
        WebDriverWait(driver, WAIT_TIMEOUT).until(
            EC.presence_of_element_located((By.TAG_NAME, "body"))
        )

        # Check if the redirect is acceptable
        if not is_acceptable_redirect(url, driver.current_url):
            logging.warning(
                f"Redirected from {url} to {driver.current_url}. Base name changed significantly. Skipping."
            )
            return  # Skip further processing if redirected to an unacceptable domain

        email = find_email_on_page(driver.page_source)

        if not email:
            subpages = ["impressum", "impressum.html", "kontakt", "kontakt.html"]
            for subpage in subpages:
                subpage_url = f"{url.rstrip('/')}/{subpage}"
                try:
                    driver.get(subpage_url)
                    logging.info(f"Visiting subpage: {subpage_url}")
                    WebDriverWait(driver, WAIT_TIMEOUT).until(
                        EC.presence_of_element_located((By.TAG_NAME, "body"))
                    )
                    email = find_email_on_page(driver.page_source)
                    if email:
                        break
                except TimeoutException:
                    logging.warning(f"Timeout visiting subpage: {subpage_url}")
                    continue
                except WebDriverException as e:
                    logging.error(
                        f"Error visiting subpage {subpage_url}: {e}", exc_info=True
                    )
                    continue

        if email:
            logging.info(f"Email found for {company_title}: {email}")
            return email, company_title, industry, url
        else:
            return None

    except TimeoutException:
        logging.error(f"Page load timeout for URL: {url}. Skipping.")
        return None
    except WebDriverException as e:
        logging.error(f"Error visiting website {url}: {e}", exc_info=True)
        return None


def check_and_store_email(email, company_title, industry, url):
    company_id = generate_company_id(url)
    customer = CustomerInfo(company_id, email, company_title, industry, url)
    customer.save_to_dynamodb()


def simulate_human_behavior(driver):
    element = driver.find_element(By.TAG_NAME, "body")
    action = ActionChains(driver)
    action.move_to_element_with_offset(
        element, random.randint(0, 100), random.randint(0, 100)
    ).perform()

    for _ in range(random.randint(1, 3)):
        driver.find_element(By.TAG_NAME, "body").send_keys(Keys.PAGE_DOWN)
        time.sleep(random.uniform(0, 1))


def scrape_industry(industry):
    progress = load_progress(industry)
    entry_count = progress["entry_count"]
    last_loaded_page = progress["last_loaded_page"]

    visited_urls = set()
    driver = initialize_driver(use_proxy=True)
    if not driver:
        logging.error("Failed to initialize WebDriver for industry scraping.")
        return

    try:
        driver.get(f"https://www.gelbeseiten.de/suche/{industry}")
        logging.info(f"Started scraping industry: {industry} from entry {entry_count}")

        if last_loaded_page > 0:
            for i in range(last_loaded_page):
                success = load_more_entries(driver)
                logging.info(
                    f"Loading more entries for {industry}: {i+1}/{last_loaded_page}"
                )
                if not success:
                    logging.warning(f"Failed to load entries at page {i+1}. Stopping.")
                    break

        with ThreadPoolExecutor(max_workers=MAX_THREADS) as executor:
            while True:
                time.sleep(0.5)
                simulate_human_behavior(driver)
                new_company_urls, entry_count = extract_new_company_urls(
                    driver, visited_urls, entry_count
                )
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
                            update_progress(progress, 1, 0)
                        except Exception as exc:
                            logging.error(
                                f"Error processing company: {exc}", exc_info=True
                            )

                logging.info("URLs processed. Attempting to load more entries.")
                more_entries = load_more_entries(driver)
                if more_entries:
                    update_progress(progress, 0, 1)
                else:
                    logging.info(f"No more entries available for {industry}.")
                    break
    finally:
        logging.debug("Quitting WebDriver after scraping industry.")
        driver.quit()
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
    parser = argparse.ArgumentParser(description="Scrape data for given industries.")
    parser.add_argument(
        "industries",
        type=str,
        nargs="+",  # This allows one or more arguments to be captured in a list
        help="Names of the industries to scrape, separated by space",
    )
    args = parser.parse_args()

    industries = args.industries

    logging.info(
        f"Starting multiprocessing scraping for industries: {', '.join(industries)}"
    )

    # Determine the number of processes to run based on available CPU cores
    num_processes = min(len(industries), cpu_count())

    # Create a pool of processes
    with Pool(processes=num_processes) as pool:
        pool.map(scrape_industry_wrapper, industries)

    logging.info("All industries have been processed.")
    if not DEBUG:
        stop_ec2_instance()


if __name__ == "__main__":
    main()

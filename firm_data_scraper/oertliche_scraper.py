import time
import logging
import os
import re
import requests
import boto3
import argparse
import json
import hashlib
import configparser
from bs4 import BeautifulSoup
from multiprocessing import Pool, cpu_count, Lock
from concurrent.futures import ThreadPoolExecutor, as_completed
from . import email_helper
from .models.customer_info import CustomerInfo
import unicodedata
import time
import random
import signal
import sys

# Logger setup
logging.basicConfig(
    format="%(asctime)s - PID: %(process)d - %(levelname)s - %(message)s",
    level=logging.INFO,
)

# Load configuration
config_path = os.path.join("firm_data_scraper", "oertliche_config.ini")
config = configparser.ConfigParser()

try:
    config.read(config_path)
    logging.info("Configuration loaded successfully.")

    DEBUG = config.getboolean("settings", "debug")
    PROGRESS_FILEPATH = config.get("settings", "progress_filepath")
    DYNAMODB_TABLE_NAME = config.get("settings", "dynamodb_table_name")
    MAX_THREADS = config.getint("settings", "max_threads")
    WAIT_TIMEOUT = config.getint("settings", "wait_timeout")

    PROXY_CONFIG = {
        "username": config.get("proxy_config", "username"),
        "password": config.get("proxy_config", "password"),
        "endpoint": config.get("proxy_config", "endpoint"),
        "port": config.get("proxy_config", "port"),
    }

    PROXIES = {
        "http": f"http://{PROXY_CONFIG['username']}:{PROXY_CONFIG['password']}@{PROXY_CONFIG['endpoint']}:{PROXY_CONFIG['port']}",
        "https": f"https://{PROXY_CONFIG['username']}:{PROXY_CONFIG['password']}@{PROXY_CONFIG['endpoint']}:{PROXY_CONFIG['port']}",
    }

    EXCLUDED_FRANCHISES = config.get("excluded_franchises", "franchises").split(", ")

except FileNotFoundError:
    logging.error(f"Configuration file not found at {config_path}. Exiting.")
    exit(1)

# DynamoDB setup
dynamodb = boto3.resource("dynamodb", region_name="eu-north-1")
table = dynamodb.Table(DYNAMODB_TABLE_NAME)

# Progress file setup
progress_dir = PROGRESS_FILEPATH
os.makedirs(progress_dir, exist_ok=True)
progress_lock = Lock()


def normalize_industry_name(industry):
    return (
        unicodedata.normalize("NFKD", industry)
        .encode("ascii", "ignore")
        .decode("utf-8")
        .replace(" ", "_")
    )


def get_progress_file_path(industry):
    normalized_industry = normalize_industry_name(industry)
    return os.path.join(progress_dir, f"progress_{normalized_industry}.json")


def load_progress(industry, process_index):
    progress_file = get_progress_file_path(industry)
    if os.path.exists(progress_file):
        with open(progress_file, "r") as file:
            progress = json.load(file)
            progress["status"] = "running"
            progress["port"] = f"{get_process_port(process_index)}"
            save_progress(industry, progress)
    else:
        progress = {
            "industry": industry,
            "recFrom": 0,
            "status": "running",
            "port": f"{get_process_port(process_index)}",
        }
        save_progress(industry, progress)
    return progress


def save_progress(industry, progress):
    progress_file = get_progress_file_path(industry)
    with progress_lock:
        with open(progress_file, "w") as file:
            json.dump(progress, file, indent=4)
        logging.info(f"Progress saved for {industry}: {progress['recFrom']} recFrom")


def is_company_unique(url, email):
    test_string = url if url else email
    if not test_string:
        logging.error("Neither URL nor email provided for uniqueness check.")
        return False

    company_id = hashlib.md5(test_string.encode()).hexdigest()
    response = table.get_item(Key={"company_id": company_id})
    return "Item" not in response


def normalize_string(s):
    return re.sub(r"\W+", "", s).lower()


def should_exclude_company(company_title):
    normalized_company_title = normalize_string(company_title)
    return any(
        re.search(rf"\b{normalize_string(franchise)}\b", normalized_company_title)
        for franchise in EXCLUDED_FRANCHISES
    )


def generate_company_id(url, email):
    identifier = url if url else email
    return hashlib.md5(identifier.encode()).hexdigest() if identifier else None


def find_email_on_page(page_source):
    EMAIL_REGEX = (
        r"[a-zA-Z0-9._%+-]+(?:@|\(at\)|\[at\]|\s+at\s+)[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"
    )
    emails = re.findall(EMAIL_REGEX, page_source, re.IGNORECASE)

    # Clean emails and decode if necessary
    cleaned_emails = []
    for email in emails:
        cleaned_email = email_helper.clean_email(email)
        if "@" not in cleaned_email:
            # Check if the email seems to be encoded with a Caesar shift (e.g., ROT13)
            possible_decoded_email = email_helper.caesar_shift_decode(
                cleaned_email, shift=13
            )
            if "@" in possible_decoded_email:
                cleaned_email = possible_decoded_email
        cleaned_emails.append(cleaned_email)

    # Filter valid emails
    valid_emails = [
        email for email in cleaned_emails if email_helper.is_email_filtered(email)
    ]

    return valid_emails[0] if valid_emails else None


def check_and_store_email(email, company_title, industry, url):
    company_id = generate_company_id(url, email)
    if company_id:
        customer = CustomerInfo(company_id, email, company_title, industry, url)
        customer.save_to_dynamodb()


def visit_page_and_find_email(url, company_title):
    try:
        logging.info(f"Looking for email on company url: {url}")
        response = requests.get(url, timeout=WAIT_TIMEOUT)
        email = find_email_on_page(response.text)

        if not email:
            subpages = ["impressum", "impressum.html", "kontakt", "kontakt.html"]
            for subpage in subpages:
                subpage_url = f"{url.rstrip('/')}/{subpage}"
                try:
                    # logging.info(f"Visiting subpage: {subpage_url}")
                    sub_response = requests.get(subpage_url, timeout=WAIT_TIMEOUT)
                    email = find_email_on_page(sub_response.text)
                    if email:
                        break
                except requests.RequestException as e:
                    logging.error(f"Error visiting subpage {subpage_url}: {e}")

        if email:
            logging.info(f"Email found for {company_title}: {email}")
        else:
            logging.info(f"No email address found for: {company_title}")

        return email

    except requests.RequestException as e:
        logging.error(f"Error visiting website {url}: {e}")
        return None


def scrape_details_page(entry_url, industry):
    try:
        response = requests.get(entry_url, timeout=WAIT_TIMEOUT, proxies=PROXIES)
        if response.status_code != 200:
            logging.error(
                f"Error fetching page {entry_url}: Status code {response.status_code}"
            )
            return

        soup = BeautifulSoup(response.text, "html.parser")

        company_title = (
            soup.select_one(".addressblock > div:nth-child(1) > h1:nth-child(1)")
            .get_text()
            .strip()
        )

        if should_exclude_company(company_title):
            logging.info(f"Excluded company: {company_title} (Industry: {industry})")
            return

        email_element = soup.select_one("a.mail[title]")
        company_url_element = soup.select_one("a.www[title]")

        email = (
            email_element["title"]
            if email_element and "@" in email_element["title"]
            else None
        )
        company_url = company_url_element["href"] if company_url_element else None

        if not company_url and not email:
            # logging.info("neither url nor email found. skipping")
            return

        if not is_company_unique(company_url, email):
            # logging.info(f"company already exists: {company_url} {email}")
            return

        if not email and company_url:
            logging.info(f"Visiting company website: {company_url}")
            email = visit_page_and_find_email(company_url, company_title)

        if email:
            logging.info(f"Found email: {email} for {company_title}")
            check_and_store_email(email, company_title, industry, company_url)

    except Exception as e:
        logging.error(f"Error scraping details page {entry_url}: {e}")


def get_process_port(process_index):
    base_port = int(config.get("proxy_config", "port"))  # Port als Integer
    port = base_port + process_index  # Port inkrementieren
    return port


def get_proxy_for_process(process_index):
    """Erstellt die Proxy-Konfiguration mit einem inkrementierten Port für jeden Prozess."""
    port = get_process_port(process_index)
    return {
        "http": f"http://{PROXY_CONFIG['username']}:{PROXY_CONFIG['password']}@{PROXY_CONFIG['endpoint']}:{port}",
        "https": f"http://{PROXY_CONFIG['username']}:{PROXY_CONFIG['password']}@{PROXY_CONFIG['endpoint']}:{port}",
    }


def scrape_entries_on_page(industry, page_url, proxy_config, max_retries=5):
    retries = 0
    backoff_factor = 1

    while retries < max_retries:
        try:
            response = requests.get(
                page_url, timeout=WAIT_TIMEOUT, proxies=proxy_config
            )
            if response.status_code != 200:
                logging.error(
                    f"Error fetching page {page_url}: Status code {response.status_code}"
                )
                retries += 1
                time.sleep(backoff_factor)
                backoff_factor *= 2  # Exponentieller Backoff
                continue

            soup = BeautifulSoup(response.text, "html.parser")
            entries = soup.select("div.hit > h2 > a")

            if DEBUG:
                for entry in entries:
                    scrape_details_page(entry["href"], industry)
            else:
                with ThreadPoolExecutor(max_workers=MAX_THREADS) as executor:
                    futures = [
                        executor.submit(scrape_details_page, entry["href"], industry)
                        for entry in entries
                    ]
                    for future in as_completed(futures):
                        future.result()

            return len(entries)

        except requests.exceptions.RequestException as e:
            logging.error(f"Request error: {e} while scraping {page_url}")
            retries += 1
            time.sleep(backoff_factor)  # Exponentieller Backoff
            backoff_factor *= 2

    logging.error(f"Failed to fetch page {page_url} after {max_retries} retries.")
    return 0


def scrape_industry(industry, process_index):
    progress = load_progress(industry, process_index)
    rec_from = progress["recFrom"]
    base_url = f"https://www.dasoertliche.de/?zvo_ok=&plz=&quarter=&district=&ciid=&kw={industry}&ci=&kgs=&buab=&zbuab=&form_name=search_nat&recFrom="

    # Hole den inkrementierten Proxy für diesen Prozess
    proxy_config = get_proxy_for_process(process_index)

    try:
        while True:
            current_url = f"{base_url}{rec_from}"
            logging.info(f"Scraping page {industry} from record {rec_from}")

            entries_count = scrape_entries_on_page(industry, current_url, proxy_config)
            if entries_count == 0:
                logging.info(f"Finished scraping industry: {industry}")
                progress["status"] = "finished"
                save_progress(industry, progress)
                break

            rec_from += entries_count
            progress["recFrom"] = rec_from
            save_progress(industry, progress)

            time.sleep(random.uniform(1, 2))

    except Exception as e:
        logging.error(f"Error scraping industry {industry}: {e}")
        progress["status"] = "stopped"
        save_progress(industry, progress)


def main():

    if DEBUG:
        logging.info("Running in DEBUG mode (sequential processing)")
        scrape_industry("Frisör")
    else:
        parser = argparse.ArgumentParser(
            description="Scrape industries from dasoertliche.de"
        )
        parser.add_argument(
            "industries", type=str, nargs="+", help="List of industries to scrape"
        )
        args = parser.parse_args()
        logging.info("Running in normal mode (parallel processing)")

        num_processes = min(len(args.industries), cpu_count())

        with Pool(processes=num_processes) as pool:
            pool.starmap(
                scrape_industry,
                [(industry, index) for index, industry in enumerate(args.industries)],
            )


if __name__ == "__main__":
    main()

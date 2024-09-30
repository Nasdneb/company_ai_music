import time
import logging
import os
import re
import requests
import boto3
from boto3.dynamodb.conditions import Key
import argparse
import json
import hashlib
import configparser
from bs4 import BeautifulSoup
from multiprocessing import Pool, cpu_count, Lock
from concurrent.futures import ThreadPoolExecutor, as_completed
from .helper import email_helper, scraper_helper
from .models.customer_info import CustomerInfo
import unicodedata
import time
import random
import signal
import sys
from fake_useragent import UserAgent


# Logger setup
logging.basicConfig(
    format="%(asctime)s - PID: %(process)d - %(levelname)s - %(message)s",
    level=logging.INFO,
)

ua = UserAgent()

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


def load_progress(industry):
    progress_file = get_progress_file_path(industry)
    if os.path.exists(progress_file):
        with open(progress_file, "r") as file:
            progress = json.load(file)
            progress["status"] = "running"
            save_progress(industry, progress)
    else:
        progress = {
            "industry": industry,
            "recFrom": 0,
            "status": "running",
        }
        save_progress(industry, progress)
    return progress


def save_progress(industry, progress):
    progress_file = get_progress_file_path(industry)
    with progress_lock:
        with open(progress_file, "w") as file:
            json.dump(progress, file, indent=4)
        logging.info(f"Progress saved for {industry}: {progress['recFrom']} recFrom")


def is_company_unique(email, table):
    """
    Überprüft, ob eine E-Mail eindeutig ist, basierend auf der E-Mail-GSI in der echten DynamoDB-Tabelle.
    """
    if not email:
        print("Keine E-Mail für den Eindeutigkeits-Check bereitgestellt.")
        return False

    # Suche nach dem Eintrag in der Tabelle unter Nutzung des E-Mail-GSI
    response = table.query(
        IndexName="email-index",  # GSI-Index für die E-Mail (achte auf den korrekten GSI-Namen in deiner Tabelle)
        KeyConditionExpression=Key("email").eq(email),
    )

    # Rückgabe, ob das Unternehmen basierend auf der E-Mail eindeutig ist
    return response["Count"] == 0


def generate_company_id(url, email):
    identifier = url if url else email
    return hashlib.md5(identifier.encode()).hexdigest() if identifier else None


def check_and_store_email(email, company_title, industry, url):
    company_id = generate_company_id(url, email)
    if company_id:
        customer = CustomerInfo(company_id, email, company_title, industry, url)
        customer.save_to_dynamodb()


def custom_request(url, use_proxy=False):
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/58.0.3029.110 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9",  # Nur HTML anfordern
        "Accept-Encoding": "gzip, deflate",
    }
    response = requests.get(
        url,
        headers=headers,
        timeout=WAIT_TIMEOUT,
        proxies=PROXY_CONFIG if use_proxy else None,
    )
    return response


def scrape_details_page(entry_url, industry):
    try:
        response = custom_request(entry_url, use_proxy=True)
        if response.status_code != 200:
            logging.error(
                f"Error fetching page {entry_url}: Status code {response.status_code}"
            )
            return

        soup = BeautifulSoup(response.text, "html.parser")

        company_title_element = soup.select_one(".name h1")
        if company_title_element:
            company_title = company_title_element.get_text().strip()
            logging.info(f"company title: {company_title}")

        else:
            print("Company title element not found. HTML structure might be different.")
            print(
                soup.select(".name")
            )  # Drucken Sie alle Elemente mit der Klasse 'name'
            company_title = None
            return

        if scraper_helper.should_exclude_company(company_title):
            logging.info(f"Excluded company: {company_title} (Industry: {industry})")
            return

        email_element = soup.select_one("a.mail[title]")
        company_url_element = soup.select_one("a.www[href]")

        email = (
            email_element["title"]
            if email_element and "@" in email_element["title"]
            else None
        )
        company_url = company_url_element["href"] if company_url_element else None

        if not company_url and not email:
            logging.info("neither url nor email found. skipping")
            return

        if not is_company_unique(company_url, email):
            logging.info(f"company already exists: {company_url} {email}")
            return

        if not email and company_url:
            logging.info(f"Visiting company website: {company_url}")
            email = scraper_helper.visit_page_and_find_email(company_url, company_title)

        if email:
            logging.info(f"Found email: {email} for {company_title}")
            check_and_store_email(email, company_title, industry, company_url)

    except Exception as e:
        logging.error(f"Error scraping details page {entry_url}: {e}")


def scrape_entries_on_page(industry, page_url, max_retries=15):
    retries = 0
    backoff_factor = 1

    while retries < max_retries:
        try:
            response = custom_request(page_url, use_proxy=True)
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


def scrape_industry(industry):
    progress = load_progress(industry)
    rec_from = progress["recFrom"]
    base_url = f"https://www.dasoertliche.de/?zvo_ok=&plz=&quarter=&district=&ciid=&kw={industry}&ci=&kgs=&buab=&zbuab=&form_name=search_nat&recFrom="

    try:
        while True:
            current_url = f"{base_url}{rec_from}"
            logging.info(f"Scraping page {industry} from record {rec_from}")

            entries_count = scrape_entries_on_page(industry, current_url)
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
            pool.map(scrape_industry, args.industries)


if __name__ == "__main__":
    main()

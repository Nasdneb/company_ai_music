from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
import requests
from firm_data_scraper.helper import google_vertex, db_helper
import time
import boto3
import concurrent.futures
import multiprocessing
import re
import logging
from requests_html import HTMLSession
import gc
from tqdm import tqdm
import threading
from functools import wraps


def start_token_refill(semaphore, max_calls_per_minute):
    """Füllt kontinuierlich die Semaphore auf, um die Rate zu limitieren."""
    refill_interval = 60 / max_calls_per_minute  # Refill alle 0,3 Sekunden für 200 RPM
    current_tokens = max_calls_per_minute  # Tracke die aktuelle Anzahl der Tokens

    while True:
        time.sleep(refill_interval)

        # Versuche, ein Token hinzuzufügen, nur wenn das Limit nicht erreicht ist
        if current_tokens < max_calls_per_minute:
            semaphore.release()  # Füge ein Token hinzu
            current_tokens += 1
            logging.info("Token refilled.")


def rate_limited(semaphore):
    """Ein Decorator, der die Semaphore nutzt, um die Rate zu limitieren."""

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            while not semaphore.acquire(timeout=0.1):  # Warte auf ein verfügbares Token
                logging.info("Waiting for token...")
            return func(*args, **kwargs)

        return wrapper

    return decorator


# Logging configuration
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)

# HTTP headers
headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/87.0.4280.88 Safari/537.36",
    "Accept": "text/html",
    "Accept-Language": "de-DE,de;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Referer": "https://www.google.de",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
}


# Selenium Chrome options
# chrome_options = Options()
# chrome_options.add_argument("--headless")
# chrome_options.add_argument("--no-sandbox")
# chrome_options.add_argument("--disable-dev-shm-usage")
# chrome_options.add_argument("--disable-gpu")  # Reduces GPU usage in headless mode
# chrome_options.add_argument(
#     "--disable-extensions"
# )  # Disables unnecessary browser extensions
# chrome_options.add_argument("--disable-infobars")  # Removes infobars from the UI
# chrome_options.add_argument(
#     "--disable-blink-features=AutomationControlled"
# )  # Helps avoid detection as automation
# chrome_options.add_argument("--remote-debugging-port=9222")  # Enables remote debugging
# chrome_options.add_argument(f"user-agent={headers['User-Agent']}")
# chrome_options.add_argument(
#     "--window-size=1920x1080"
# )  # Ensures consistent viewport size
# chrome_options.add_argument("--disable-features=OptimizationHints")

# List of known social media domains
SOCIAL_MEDIA_DOMAINS = [
    "facebook.com",
    "instagram.com",
    "twitter.com",
    "linkedin.com",
    "youtube.com",
    "pinterest.com",
    "tiktok.com",
    "snapchat.com",
    "googleplus.com",
    "plus.google.com",
]

# Initialize DynamoDB
dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table("company_info")


def normalize_url(url):
    parsed_url = urlparse(url)
    return parsed_url.netloc + parsed_url.path.rstrip("/")


def request_html_response(url):
    """Fetches the page HTML using requests with a 5-second timeout."""
    try:
        response = requests.get(url, headers=headers, timeout=5)
        response.raise_for_status()  # Prüft auf HTTP-Fehler
        page_source = response.text
        final_url = response.url  # Die endgültige URL nach Weiterleitungen
    except requests.exceptions.RequestException as e:
        # Nur eine einfache Fehlermeldung ohne Stacktrace loggen
        logging.error(f"Error fetching URL {url}: {e}", exc_info=False)
        page_source = None
        final_url = None
    return page_source, final_url


def fetch_page_text(url):
    try:
        response = requests.get(url, headers=headers, timeout=5)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        for script in soup(["script", "style"]):
            script.extract()
        text = soup.get_text(separator="\n")
        clean_text = "\n".join(
            line.strip() for line in text.splitlines() if line.strip()
        )
        clean_text = re.sub(r"\xad", "", clean_text)
        del response, soup
        gc.collect()
        return clean_text
    except requests.exceptions.RequestException as e:
        logging.error(f"Error fetching page text for {url}: {e}")
        return None


def fetch_page_and_links(url):
    try:
        page_source, final_url = request_html_response(url)
        if page_source is None:
            return None, []

        soup = BeautifulSoup(page_source, "html.parser")
        internal_links = get_internal_links(soup, final_url)
        return final_url, internal_links
    except Exception as e:
        logging.error(f"Error fetching URL {url}: {e}")
        return None, []


def get_internal_links(soup, base_url):
    links = set()
    base_domain = urlparse(base_url).netloc
    normalized_base_url = normalize_url(base_url)

    for link in soup.find_all("a", href=True):
        href = link["href"]
        full_url = urljoin(base_url, href)
        normalized_url = normalize_url(full_url)

        if (
            urlparse(full_url).netloc == base_domain
            and normalized_url != normalized_base_url
            and full_url not in links
        ):
            links.add(full_url)
        if len(links) >= 4:
            break

    return list(links)


def extract_text_from_website(main_url):
    texts = []
    base_url, internal_links = fetch_page_and_links(main_url)
    logging.info(f"Fetched {len(internal_links)} internal links")
    if base_url is None:
        logging.warning(f"Error accessing main URL {main_url}.")
        return ""

    landing_text = fetch_page_text(base_url)
    if landing_text:
        texts.append(landing_text)
    else:
        logging.warning(f"No text from main URL {base_url}")

    for url in internal_links[:4]:
        page_text = fetch_page_text(url)
        if page_text:
            texts.append(page_text)
        else:
            logging.warning(f"No text from URL {url}")

    full_text = "\n".join(texts)
    return clean_text(full_text)


def clean_text(text, max_length=20000):
    text = re.sub(r"[^\S\n]+", " ", text)
    text = re.sub(r"\n+", "\n", text)
    text = re.sub(r"[^a-zA-Z0-9\s\n.,!?äöüÄÖÜß]", "", text)
    text = text.strip()
    if len(text) > max_length:
        text = text[:max_length]
    return text


def generate_music_description_from_url(url, company_title, company_industry):
    company_info = extract_text_from_website(url)
    if not company_info:
        return ""
    return google_vertex.generate_summary(company_info, company_title, company_industry)


@rate_limited
def call_google_api(company_info, company_title, company_industry):
    return google_vertex.generate_summary(company_info, company_title, company_industry)


def is_social_media_url(url):
    return any(domain in url for domain in SOCIAL_MEDIA_DOMAINS)


def process_item(item):
    start_time = time.time()

    if item.get("company_description"):
        logging.info("Already has description. Skipping.")
        return
    url = item.get("url")
    logging.info(f"Processing item with URL: {url}")
    if not url or is_social_media_url(url):
        return

    description = generate_music_description_from_url(
        url, item.get("company_title"), item.get("industry")
    )
    if description:
        logging.info(f"Description for URL {url}: {description[:100]}")
        table.update_item(
            Key={"company_id": item["company_id"]},
            UpdateExpression="SET company_description = :desc",
            ExpressionAttributeValues={":desc": description},
        )

    end_time = time.time()
    duration = end_time - start_time
    logging.info(f"Time taken to process item with URL {url}: {duration:.2f} seconds")

    return description


def main():
    # Initialisiere den Manager und die Semaphore im Hauptprozess
    manager = multiprocessing.Manager()
    semaphore = manager.Semaphore(200)  # Startet mit 0 Tokens

    # Starte den Token-Refill-Prozess nur einmal im Hauptprozess
    max_calls_per_minute = 200
    refill_process = multiprocessing.Process(
        target=start_token_refill, args=(semaphore, max_calls_per_minute)
    )
    refill_process.daemon = True
    refill_process.start()

    # Fetch items from DynamoDB (Mocking this with db_helper function)
    # items = db_helper.fetch_items_concurrently(limit=80000)
    ids = ["sjflsdjfklds8979sdf7798sdf798ds7f"]
    items = db_helper.get_items_by_company_ids(ids)
    total_items = len(items)
    print(f"Fetched {total_items} items from DynamoDB.")

    with concurrent.futures.ProcessPoolExecutor(max_workers=15) as executor:
        with tqdm(total=total_items, desc="Processing Items", unit="item") as pbar:
            futures = {executor.submit(process_item, item): item for item in items}

            for future in concurrent.futures.as_completed(futures):
                try:
                    result = future.result()
                    pbar.update(1)
                except Exception as e:
                    logging.error(f"Error processing item: {e}")
                    pbar.update(1)


if __name__ == "__main__":
    main()

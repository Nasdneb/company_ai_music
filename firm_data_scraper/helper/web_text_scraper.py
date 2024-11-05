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


class TokenBucketRateLimiter:
    def __init__(self, max_calls_per_interval, interval):
        self.max_calls = max_calls_per_interval
        self.interval = interval
        self.tokens = max_calls_per_interval
        self.lock = threading.Lock()
        self.last_refill = time.time()
        self.refill_thread = threading.Thread(target=self.refill_tokens)
        self.refill_thread.daemon = True
        self.refill_thread.start()

    def refill_tokens(self):
        while True:
            time.sleep(self.interval)
            with self.lock:
                self.tokens = self.max_calls
                self.last_refill = time.time()

    def acquire(self):
        while True:
            with self.lock:
                if self.tokens > 0:
                    self.tokens -= 1
                    logging.debug(f"Token acquired. Tokens left: {self.tokens}")
                    return
                else:
                    logging.info("No tokens available. Waiting...")
            time.sleep(0.01)


# Set your desired rate limit for Google Vertex AI calls
MAX_VERTEX_CALLS_PER_MINUTE = 200
vertex_ai_rate_limiter = TokenBucketRateLimiter(
    max_calls_per_interval=MAX_VERTEX_CALLS_PER_MINUTE,
    interval=60.0,  # Refill every 60 seconds
)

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
    vertex_ai_rate_limiter.acquire()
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
    # Fetch items from DynamoDB (Mocking this with db_helper function)
    items = db_helper.fetch_items_concurrently(limit=80000)
    total_items = len(items)
    print(f"Fetched {total_items} items from DynamoDB.")

    # Verwende ThreadPoolExecutor anstelle von ProcessPoolExecutor
    with concurrent.futures.ThreadPoolExecutor(max_workers=20) as executor:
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

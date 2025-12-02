from firm_data_scraper.helper import google_vertex, db_helper
import time
import boto3
import concurrent.futures
import multiprocessing
import re
import logging
import gc
from tqdm import tqdm
from urllib.parse import urljoin, urlparse
import asyncio
from playwright.async_api import async_playwright


# Logging configuration
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)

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

max_internal_links = 6

# Initialize DynamoDB
dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table("company_info")


def normalize_url(url):
    parsed_url = urlparse(url)
    return parsed_url.netloc + parsed_url.path.rstrip("/")


async def fetch_html_and_links(url, browser):
    """Fetches the HTML and extracts internal links from a webpage using Playwright."""
    try:
        context = await browser.new_context()
        page = await context.new_page()
        await page.goto(url, timeout=30000)  # Timeout von 30 Sekunden
        html = await page.content()
        final_url = page.url
        internal_links = extract_internal_links(html, final_url)
        await context.close()
        return html, final_url, internal_links
    except Exception as e:
        logging.error(f"Error fetching URL {url} with Playwright: {e}")
        return None, None, []


def extract_internal_links(html, base_url):
    """Extracts internal links from the HTML using BeautifulSoup."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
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
        if len(links) >= max_internal_links:
            break

    return list(links)


async def fetch_text(url, browser):
    """Fetches the text content from a webpage using Playwright."""
    try:
        context = await browser.new_context()
        page = await context.new_page()
        await page.goto(url, timeout=30000)
        content = await page.content()
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(content, "html.parser")
        for script in soup(["script", "style"]):
            script.extract()
        text = soup.get_text(separator="\n")
        clean_text = "\n".join(
            line.strip() for line in text.splitlines() if line.strip()
        )
        return clean_text
    except Exception as e:
        logging.error(f"Error fetching text for URL {url}: {e}")
        return None


async def extract_text_from_website(main_url, browser):
    """Extracts text from the main URL and its internal links."""
    texts = []
    html, base_url, internal_links = await fetch_html_and_links(main_url, browser)
    logging.info(f"Fetched {len(internal_links)} internal links")
    if base_url is None:
        logging.warning(f"Error accessing main URL {main_url}.")
        return ""

    landing_text = await fetch_text(base_url, browser)
    if landing_text:
        texts.append(landing_text)
    else:
        logging.warning(f"No text from main URL {base_url}")

    for url in internal_links[:max_internal_links]:
        page_text = await fetch_text(url, browser)
        if page_text:
            texts.append(page_text)
        else:
            logging.warning(f"No text from URL {url}")

    full_text = "\n".join(texts)
    return clean_text(full_text)


def clean_text(text, max_length=20000):
    """Cleans the text by removing unnecessary characters."""
    text = re.sub(r"[^\S\n]+", " ", text)
    text = re.sub(r"\n+", "\n", text)
    text = re.sub(r"[^a-zA-Z0-9\s\n.,!?äöüÄÖÜß]", "", text)
    text = text.strip()
    if len(text) > max_length:
        text = text[:max_length]
    return text


async def process_item(item, browser):
    """Processes a single item by extracting text and saving it to DynamoDB."""
    start_time = time.time()

    if item.get("company_description") and len(item.get("company_description")) >= 10:
        logging.info("Already has description. Skipping.")
        return
    url = item.get("url")
    logging.info(f"Processing item with URL: {url}")
    if not url or is_social_media_url(url):
        return

    description = await extract_text_from_website(url, browser)

    summary = google_vertex.generate_summary(
        description, item.get("company_title"), item.get("industry")
    )

    if description:
        logging.info(f"Description for URL {url}: {summary[:100]}")
        table.update_item(
            Key={"company_id": item["company_id"]},
            UpdateExpression="SET company_description = :desc",
            ExpressionAttributeValues={":desc": summary},
        )

    end_time = time.time()
    duration = end_time - start_time
    logging.info(f"Time taken to process item with URL {url}: {duration:.2f} seconds")

    return summary


def is_social_media_url(url):
    """Checks if a URL is a social media URL."""
    return any(domain in url for domain in SOCIAL_MEDIA_DOMAINS)


async def main():
    """Main function to process items in parallel using Playwright."""
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)

        # Mocking DynamoDB fetch
        ids = ["f17697aec32189e8d42831872c72b9eb"]
        items = db_helper.get_items_by_company_ids(ids)
        total_items = len(items)
        print(f"Fetched {total_items} items from DynamoDB.")

        tasks = []
        for item in items:
            tasks.append(process_item(item, browser))

        with tqdm(total=total_items, desc="Processing Items", unit="item") as pbar:
            for task in asyncio.as_completed(tasks):
                await task
                pbar.update(1)

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())

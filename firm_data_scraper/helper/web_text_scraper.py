import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
from dotenv import load_dotenv
from firm_data_scraper.helper import google_vertex, db_helper
import os
import time
import boto3
import concurrent.futures
from threading import Semaphore
from tqdm import tqdm
import threading
import re

import logging

# Lade die Umgebungsvariablen aus der .env-Datei
load_dotenv()
# Logging konfigurieren
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)


class RateLimiter:
    def __init__(self, rate_limit_per_minute):
        self.rate_limit_per_minute = rate_limit_per_minute
        self.semaphore = Semaphore(rate_limit_per_minute)
        self.reset_interval = 60  # 60 seconds = 1 minute

        # Starten Sie die Semaphore-Reset-Logik in einem separaten Thread
        reset_thread = threading.Thread(target=self._reset_semaphore, daemon=True)
        reset_thread.start()

    def _reset_semaphore(self):
        while True:
            time.sleep(self.reset_interval)
            self.semaphore = Semaphore(self.rate_limit_per_minute)

    def acquire(self):
        self.semaphore.acquire()


# Initialisieren des Rate-Limiters für 200 Anfragen pro Minute
rate_limiter = RateLimiter(rate_limit_per_minute=200)


# DynamoDB initialisieren
dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table("company_info")


# Funktion zur Normalisierung der URL
def normalize_url(url):
    parsed_url = urlparse(url)
    return parsed_url.netloc + parsed_url.path.rstrip("/")


def fetch_page_text(url):
    """Holt den Text von einer URL und gibt den Text und die Soup zurück."""
    response = requests.get(url, headers=headers)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    page_text = soup.get_text(separator="\n").strip()  # Extrahiert den reinen Text
    return page_text, soup


headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/87.0.4280.88 Safari/537.36",
    "Accept": "text/html",  # Nur HTML akzeptieren
    "Accept-Language": "de-DE,de;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
    "Referer": "https://www.google.de",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
}


def fetch_page_and_links(url):
    """Holt die endgültige URL und extrahiert bis zu 4 interne Links."""
    try:
        # Erste Anfrage, um den endgültigen Redirect zu erhalten
        response = requests.get(url, headers=headers)
        response.raise_for_status()

        # Redirected URL als neue base_url speichern
        base_url = response.url  # Die endgültige URL nach Redirect
        print(f"Actual base URL after redirect: {base_url}")

        # BeautifulSoup verwenden, um die Seite zu parsen
        soup = BeautifulSoup(response.text, "html.parser")

        # Interne Links abrufen
        internal_links = get_internal_links(soup, base_url)
        return (
            base_url,
            internal_links,
        )  # Gibt die endgültige base_url und die internen Links zurück
    except requests.RequestException as e:
        logging.error(f"Fehler beim Abrufen der URL {url}: {e}")
        return None, []  # None für base_url und leere Liste für internal_links


# Funktion zum Sammeln interner Links (bis zu 4)
def get_internal_links(soup, base_url):
    links = set()
    base_domain = urlparse(base_url).netloc
    normalized_base_url = normalize_url(base_url)

    for link in soup.find_all("a", href=True):
        href = link["href"]
        full_url = urljoin(base_url, href)
        normalized_url = normalize_url(full_url)

        # Prüfen, ob der Link zur gleichen Domain gehört und nicht die `base_url` selbst ist
        if (
            urlparse(full_url).netloc == base_domain
            and normalized_url != normalized_base_url  # Nicht die `base_url` selbst
            and full_url not in links  # Noch nicht hinzugefügt
        ):
            links.add(full_url)

        # Abbruchbedingung für max. 4 Links
        if len(links) >= 4:
            break

    return list(links)


# Funktion zum Extrahieren von Text aus der Website und internen Seiten
def extract_text_from_website(main_url):
    texts = []

    # Abrufen der Hauptseite und finalen base_url nach Redirects
    base_url, internal_links = fetch_page_and_links(main_url)
    if base_url is None:
        logging.warning(f"Fehler beim Aufrufen von Haupt-URL {base_url}.")
        return ""

    logging.info(f"extracted {len(internal_links)} internal links")
    # Text von der Hauptseite abrufen
    landing_text, _ = fetch_page_text(base_url)
    if not landing_text:
        logging.warning(f"Kein Text von der Haupt-URL {base_url} erhalten.")
        return ""
    else:
        texts.append(landing_text)

    # Bis zu 4 interne Links verarbeiten
    for url in internal_links[:4]:
        try:
            page_text, _ = fetch_page_text(url)
            if page_text:
                texts.append(page_text)
            else:
                logging.warning(f"Kein Text von URL {url} erhalten.")
        except requests.RequestException as e:
            logging.error(f"Fehler beim Abrufen von {url}: {e}")

    # Gesamten Text der Hauptseite und Unterseiten kombinieren
    full_text = "\n".join(texts)
    cleaned_text = clean_text(full_text)  # Bereinigter Text
    return cleaned_text


def clean_text(text, max_length=20000):
    # Entfernt überflüssige Leerzeichen und spezielle Steuerzeichen außer Satzzeichen
    text = re.sub(
        r"[^\S\n]+", " ", text
    )  # Ersetzt mehrere Leerzeichen durch ein einzelnes Leerzeichen
    text = re.sub(
        r"\n+", "\n", text
    )  # Ersetzt mehrere Zeilenumbrüche durch einen einzigen
    text = re.sub(
        r"[^a-zA-Z0-9\s\n.,!?äöüÄÖÜß]", "", text
    )  # Entfernt unerwünschte Sonderzeichen außer ., !, ?, ä, ö, ü
    # Entfernt unerwünschte Sonderzeichen außer ., !, ?

    # Optionale: Entfernen von überflüssigen Zeilenumbrüchen am Anfang und Ende
    text = text.strip()

    # Kürzt den Text auf die maximale Länge (20.000 Zeichen)
    if len(text) > max_length:
        text = text[:max_length]

    return text


# Hauptfunktion zur Generierung der Musikbeschreibung
def generate_music_description_from_url(url):
    """
    Erzeugt eine Firmenmusik-Beschreibung basierend auf der Website-URL.

    Args:
        url (str): Die URL der Hauptseite der Firma.

    Returns:
        str: Die generierte Firmenbeschreibung oder ein leerer String, falls keine Infos gefunden wurden.
    """
    print(f"hole url infos für {url}")
    company_info = extract_text_from_website(url)
    if not company_info:
        return ""  # Wenn keine Firmeninfos gefunden wurden, direkt leerer String zurückgeben
    return google_vertex.generate_summary(company_info)


# Die Funktion, die für jedes Item ausgeführt wird
def process_item(item):
    if item.get("company_description"):
        logging.info(f"Already has description. Skipping")
        return
    url = item.get("url")
    logging.info(f"Processing item with URL: {url}")
    if not url:
        return None

    # Rate-Limiter nutzen
    rate_limiter.acquire()

    # Unternehmensbeschreibung generieren
    description = generate_music_description_from_url(url)
    # Logging mit einem Auszug von 100 Zeichen der Beschreibung
    if description:
        logging.info(f"Got description for URL {url}: {description[:100]}")
    else:
        logging.info(f"No description for URL {url}")

    # Update des Items in DynamoDB
    table.update_item(
        Key={
            "company_id": item["company_id"]
        },  # assuming 'company_id' is the primary key
        UpdateExpression="SET company_description = :desc",
        ExpressionAttributeValues={":desc": description},
    )
    return description


def sequential_processing_test():
    print("fetching items from db...")
    items = db_helper.fetch_items_concurrently(limit=80000)
    total_items = len(items)
    print(f"Fetched {total_items} items from DynamoDB for sequential processing test.")

    with tqdm(
        total=total_items, desc="Processing Items Sequentially", unit="item"
    ) as pbar:
        for item in items:
            try:
                process_item(item)
                pbar.update(1)
            except Exception as e:
                logging.error(f"Error processing item: {e}")
                pbar.update(1)


def main():
    # Items abrufen
    items = db_helper.fetch_items_concurrently(limit=80000)
    total_items = len(items)
    print(f"Fetched {total_items} items from DynamoDB.")

    # Fortschrittsanzeige mit tqdm
    with tqdm(total=total_items, desc="Processing Items", unit="item") as pbar:
        # Verarbeitung in parallelen Workern
        with concurrent.futures.ThreadPoolExecutor(max_workers=17) as executor:
            # Die Funktion process_item wird für jedes Item aufgerufen
            futures = {executor.submit(process_item, item): item for item in items}

            # Ergebnisse und Exceptions abfragen
            for future in concurrent.futures.as_completed(futures):
                try:
                    result = future.result()
                    if result:
                        pbar.update(1)
                except Exception as e:
                    logging.error(f"Error processing item: {e}")
                    pbar.update(1)


# Beispiel der Nutzung
if __name__ == "__main__":
    # sequential_processing_test()
    sequential_processing_test()

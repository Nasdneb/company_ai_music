from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse

import requests
from firm_data_scraper.helper import google_vertex, db_helper
import time
import boto3
import concurrent.futures
from threading import Semaphore
from tqdm import tqdm
import threading
import re
from requests_html import HTMLSession
import gc
import logging

# Logging konfigurieren
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)

# Liste bekannter Social-Media-Domains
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

# Header für User-Agent
user_agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/87.0.4280.88 Safari/537.36"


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


def request_html_response(url):
    with HTMLSession() as session:
        response = session.get(url, headers=headers, timeout=10)

        # JavaScript ausführen
        response.html.render(timeout=10)

        return response


def fetch_page_text(url):
    """Holt den Text von einer URL mit benutzerdefiniertem User-Agent und ohne Bilder."""
    try:
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()  # Stellt sicher, dass keine Fehler aufgetreten sind

        # Verwenden Sie BeautifulSoup, um den Text zu extrahieren
        soup = BeautifulSoup(response.text, "html.parser")

        # Entfernen Sie alle Skripte und Styles
        for script in soup(["script", "style"]):
            script.extract()  # Entfernt das Tag und seinen Inhalt

        # Extrahieren Sie den reinen Text
        text = soup.get_text(separator="\n")

        # Bereinigen Sie überflüssige Leerzeichen und Zeilenumbrüche
        clean_text = "\n".join(
            line.strip() for line in text.splitlines() if line.strip()
        )
        # Soft Hyphens entfernen
        clean_text = re.sub(r"\xad", "", clean_text)

        # Speicherintensive Objekte löschen
        del response, soup
        gc.collect()  # Garbage Collector aufrufen

        return clean_text
    except requests.exceptions.RequestException as e:
        print(f"Fehler beim Abrufen der URL {url}: {e}")
        return None


def fetch_page_and_links(url):
    """Holt die endgültige URL nach Redirects und extrahiert bis zu 4 interne Links."""
    try:
        # Anfrage an die URL und JavaScript ausführen
        response = request_html_response(url)

        # Endgültige URL nach allen Redirects
        final_url = response.url
        print(f"Actual base URL after redirect: {final_url}")

        # BeautifulSoup verwenden, um die Seite zu parsen
        soup = BeautifulSoup(response.html.html, "html.parser")

        # Interne Links abrufen
        internal_links = get_internal_links(soup, final_url)
        return (
            final_url,
            internal_links,
        )  # Gibt die endgültige base_url und die internen Links zurück
    except Exception as e:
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
    landing_text = fetch_page_text(base_url)
    if not landing_text:
        logging.warning(f"Kein Text von der Haupt-URL {base_url} erhalten.")
        return ""
    else:
        texts.append(landing_text)

    # Bis zu 4 interne Links verarbeiten
    for url in internal_links[:4]:
        try:
            page_text = fetch_page_text(url)
            if page_text:
                texts.append(page_text)
            else:
                logging.warning(f"Kein Text von URL {url} erhalten.")
        except Exception as e:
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
    text = re.sub(r"\.([a-zA-Z0-9-_]+){[^}]*}", "", text)  # CSS-Klassen
    text = re.sub(r"\{[^}]*\}", "", text)  # Inline-Stile
    text = re.sub(r"media\s[^{]*{[^}]*}", "", text)  # media queries

    # Entferne !important und andere CSS-Angaben wie background, padding, etc.
    text = re.sub(r"!important", "", text)
    text = re.sub(
        r"\b(background|padding|margin|position|font-size|color|border|width|height)[-a-z]*\s*[:\s][^;]*;",
        "",
        text,
    )
    text = re.sub(r"url\([^)]+\)", "", text)  # Entferne url(...) Muster
    text = re.sub(r"#[0-9a-fA-F]{3,6}", "", text)  # Entferne Hex-Farbcodes

    # Optionale: Entfernen von überflüssigen Zeilenumbrüchen am Anfang und Ende
    text = text.strip()

    # Kürzt den Text auf die maximale Länge (20.000 Zeichen)
    if len(text) > max_length:
        text = text[:max_length]

    return text


# Hauptfunktion zur Generierung der Musikbeschreibung
def generate_music_description_from_url(url, company_title, company_industry):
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
    return google_vertex.generate_summary(
        company_info,
        company_title,
        company_industry,
    )


def is_social_media_url(url):
    """Prüft, ob die URL zu einer Social-Media-Seite gehört."""
    return any(domain in url for domain in SOCIAL_MEDIA_DOMAINS)


# Die Funktion, die für jedes Item ausgeführt wird
def process_item(item):
    if item.get("company_description"):
        logging.info(f"Already has description. Skipping")
        return
    url = item.get("url")
    logging.info(f"Processing item with URL: {url}")
    if not url:
        return None
    if is_social_media_url(url):
        logging.info(f"URL is a social media page ({url}). Skipping.")
        return

    # Rate-Limiter nutzen
    rate_limiter.acquire()

    # Unternehmensbeschreibung generieren
    description = generate_music_description_from_url(
        url,
        item.get("company_title"),
        item.get("industry"),
    )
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
    sequential_processing_test()
    # extract_text_from_website("https://iq-elektro-neuberger.de")

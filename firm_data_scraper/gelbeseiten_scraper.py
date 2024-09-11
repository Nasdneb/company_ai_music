import logging
import time
import base64
import re
import random
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import (
    TimeoutException,
    StaleElementReferenceException,
    WebDriverException,
)
from webdriver_manager.chrome import ChromeDriverManager

# Logging-Konfiguration
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)


# Proxy-Konfiguration
def get_proxy():
    username = "brd-customer-hl_77b8b326-zone-residential_proxy1-country-de"
    password = "nmd20688au6x"
    port = 22225
    session_id = random.random()
    proxy_url = (
        f"http://{username}-session-{session_id}:{password}@brd.superproxy.io:{port}"
    )
    return proxy_url


# WebDriver-Konfiguration mit Proxy
def initialize_driver(useProxy=False):
    options = Options()
    options.add_argument("--headless")  # Headless-Modus aktivieren
    options.add_argument("--disable-gpu")  # Für Headless-Modus erforderlich
    options.add_argument("--window-size=1920,1080")  # Fenstergröße im Headless-Modus
    options.add_argument("--disable-extensions")  # Erweiterungen deaktivieren
    options.add_argument("--no-sandbox")  # Sandbox deaktivieren
    options.add_argument("--disable-dev-shm-usage")  # /dev/shm nicht verwenden
    options.add_argument(
        f"user-agent={get_random_user_agent()}"
    )  # Zufälliger User-Agent

    # Proxy-Einstellungen
    proxy_url = get_proxy()
    if useProxy:
        options.add_argument(f"--proxy-server={proxy_url}")

    # WebDriver-Initialisierung
    webdriver_service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=webdriver_service, options=options)
    return driver


# Zufälliger User-Agent (wie zuvor definiert)
def get_random_user_agent():
    user_agents = [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/85.0.4183.121 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_6) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/14.0.3 Safari/605.1.15",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:82.0) Gecko/20100101 Firefox/82.0",
        # Weitere User-Agent-Strings hinzufügen
    ]
    return random.choice(user_agents)


# Branchenliste
INDUSTRIES = [
    "Frisör",
    "Maler",
    "Elektriker",
    "Klempner",
    "Heizung",
    "Restaurants",
    "Blumen",
    "Baufirmen",
    "Gebäudereinigung",
    "Kurierdienste",
    "Spediteure",
    "Hotels",
    "Immobilien",
    "Massage",
    "Landschaftsbau",
    "Reisebüro",
    "Schreiner",
    "Metzger",
    "Taxiunternehmen",
    "Versicherung",
    "Finanzberatung",
]

WAIT_TIMEOUT = 20  # Timeout für WebDriverWait in Sekunden


def close_cookie_banner(driver):
    try:
        # Versuch, das Cookie-Banner zu schließen, falls vorhanden
        cookie_button = WebDriverWait(driver, 5).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, ".cmpboxbtn.cmpboxbtnyes"))
        )
        cookie_button.click()
        logging.info("Cookie-Banner geschlossen.")
    except Exception as e:
        logging.info(
            "Kein Cookie-Banner gefunden oder Fehler beim Schließen des Banners."
        )


def search_industry(driver, industry):
    driver.get("https://www.gelbeseiten.de/")
    logging.info(f"Webseite geladen: https://www.gelbeseiten.de/")

    # Schließe das Cookie-Banner, falls vorhanden
    close_cookie_banner(driver)

    try:
        # Sucheingabe setzen und Suche starten
        search_field = driver.find_element(By.CSS_SELECTOR, "#what_search")
        search_field.clear()
        search_field.send_keys(industry)

        search_button = driver.find_element(By.CSS_SELECTOR, "button.gc-btn")

        # Klick per JavaScript ausführen, um Interceptions zu vermeiden
        driver.execute_script("arguments[0].click();", search_button)
        logging.info(f"Suche gestartet für Branche: {industry}")

    except Exception as e:
        logging.error(f"Fehler beim Ausführen der Suche: {str(e)}")
        driver.quit()
        return False
    return True


def extract_new_company_urls(driver, visited_urls, last_entry_count):
    try:
        # Warte darauf, dass neue Einträge hinzugefügt werden
        WebDriverWait(driver, 10).until(
            EC.presence_of_element_located(
                (
                    By.CSS_SELECTOR,
                    f"article.mod-Treffer:nth-child({last_entry_count + 1})",
                )
            )
        )

        # Hole nur die neuen Einträge
        new_entries = driver.find_elements(
            By.CSS_SELECTOR, f"article.mod-Treffer:nth-child(n+{last_entry_count + 1})"
        )
        logging.info(f"Anzahl neuer Treffer-Elemente: {len(new_entries)}")

        new_company_urls = []
        for element in new_entries:
            try:
                # Finde den Website-Button und dekodiere die URL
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
                            company_title_element = element.find_element(
                                By.CSS_SELECTOR, "h2.mod-Treffer__name"
                            )
                            company_title = company_title_element.text.strip()
                            logging.info(
                                f"Neue Website-URL direkt extrahiert und dekodiert: {website_url}"
                            )
                            new_company_urls.append((website_url, company_title))
                            visited_urls.add(website_url)
            except Exception as e:
                logging.error(
                    f"Fehler bei der Verarbeitung des Eintrags: {str(e)}", exc_info=True
                )

        # Update der Anzahl der verarbeiteten Einträge
        last_entry_count += len(new_entries)
        return new_company_urls, last_entry_count
    except Exception as e:
        logging.error(f"Fehler beim Extrahieren der neuen URLs: {str(e)}")
        return [], last_entry_count


def load_more_entries(driver):
    try:
        load_more_button = WebDriverWait(driver, WAIT_TIMEOUT).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, "#mod-LoadMore--button"))
        )
        driver.execute_script("arguments[0].click();", load_more_button)
        time.sleep(2)  # Kurze Wartezeit nach dem Klick
        logging.info("Mehr Einträge geladen.")
        return True
    except Exception as e:
        logging.info(
            "Keine weiteren Einträge zu laden oder Fehler beim Klicken auf 'Mehr anzeigen'. Beende die Suche in dieser Branche."
        )
        return False


def scrape_company_details(driver, industry):
    visited_urls = set()  # Set zum Speichern der bereits besuchten URLs
    last_entry_count = 0  # Anzahl der bisher verarbeiteten Einträge

    while True:
        time.sleep(1)  # Kurze Wartezeit, um sicherzustellen, dass die Seite geladen ist
        # Extrahiere nur neue URLs und Titel der Firmeneinträge
        new_company_urls, last_entry_count = extract_new_company_urls(
            driver, visited_urls, last_entry_count
        )

        # Überspringe das E-Mail-Scraping und drücke direkt "Mehr anzeigen"
        if not load_more_entries(driver):
            break


# Die folgenden Funktionen bleiben im Code, werden aber momentan nicht aufgerufen.
def visit_pages_and_find_emails(driver, urls, industry):
    for url, company_title in urls:
        if not visit_page_and_find_email(driver, url, industry, company_title):
            logging.info(f"Maximale Versuchsanzahl erreicht. Überspringe: {url}")


def visit_page_and_find_email(driver, url, industry, company_title):
    attempt = 0
    max_attempts = 3  # Maximal drei Versuche, um die Seite zu besuchen
    while attempt < max_attempts:
        try:
            driver.get(url)
            WebDriverWait(driver, WAIT_TIMEOUT).until(
                EC.presence_of_element_located((By.TAG_NAME, "body"))
            )
            logging.info(f"Besuche Webseite: {url}")

            # Suche auf der Hauptseite nach einer E-Mail-Adresse
            email = find_email_on_page(driver)
            if email:
                print_company_details(company_title, email, industry)
                return True

            # Liste der gängigen Unterseiten und spezifische URLs mit Endungen wie .html
            subpages = [
                "impressum",
                "kontakt",
                "about",
                "ueber-uns",
                "contact",
                "impressum.html",
                "kontakt.html",
                "about.html",
                "ueber-uns.html",
                "contact.html",
            ]

            for subpage in subpages:
                try:
                    # Versuche, die Unterseite zu besuchen
                    subpage_url = f"{url.rstrip('/')}/{subpage}"  # Sicherstellen, dass keine doppelten Slashes entstehen
                    driver.get(subpage_url)
                    WebDriverWait(driver, WAIT_TIMEOUT).until(
                        EC.presence_of_element_located((By.TAG_NAME, "body"))
                    )
                    logging.info(f"Besuche Unterseite: {subpage_url}")

                    # Suche nach E-Mail auf der Unterseite
                    email = find_email_on_page(driver)
                    if email:
                        print_company_details(company_title, email, industry)
                        return True
                except Exception as e:
                    logging.info(f"Fehler beim Laden der Unterseite {subpage_url}: {e}")

            logging.info(f"Keine E-Mail-Adresse gefunden für: {company_title}")
            return False

        except WebDriverException as e:
            attempt += 1
            logging.error(
                f"Fehler beim Besuchen der Webseite {url}: {e}. Versuch {attempt} von {max_attempts}."
            )
            time.sleep(2)  # Kurze Wartezeit vor erneutem Versuch

    return False


def find_email_on_page(driver):
    # Suche nach E-Mail-Adressen auf der aktuellen Seite
    page_source = driver.page_source
    # Suche nach regulären E-Mails und alternativen Schreibweisen
    EMAIL_REGEX = r"[a-zA-Z0-9._%+-]+(@|\(at\)|\[at\]| at )[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"
    emails = re.findall(EMAIL_REGEX, page_source, re.IGNORECASE)
    # Bereinige und validiere die E-Mails, die durch alternative Schreibweisen gefunden wurden
    cleaned_emails = [
        clean_email(email) for email in emails if "@" in clean_email(email)
    ]
    if cleaned_emails:
        return cleaned_emails[0]  # Nimm die erste gefundene E-Mail-Adresse
    return None


def clean_email(email):
    # Bereinige alternative Schreibweisen von E-Mails
    email = re.sub(r"\s*\(at\)\s*", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\[at\]\s*", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\|\s*at\s*\|\s*", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\(dot\)\s*", ".", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\[dot\]\s*", ".", email, flags=re.IGNORECASE)
    return email


def print_company_details(company_title, email, industry):
    # Ausgabe der gefundenen Daten
    print(f"Unternehmens-Titel: {company_title}")
    print(f"E-Mail-Adresse: {email}")
    print(f"Branche: {industry}")


def scrape_all_industries():
    driver = initialize_driver(True)
    for industry in INDUSTRIES:
        if search_industry(driver, industry):
            scrape_company_details(driver, industry)
        else:
            logging.error(f"Suche fehlgeschlagen für Branche: {industry}")
            break

    driver.quit()


if __name__ == "__main__":
    scrape_all_industries()

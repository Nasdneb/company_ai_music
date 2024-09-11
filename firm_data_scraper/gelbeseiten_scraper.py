import logging
import time
import base64
import re
import os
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
from extension import proxies

# Logging-Konfiguration
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)


# WebDriver-Konfiguration mit Proxy
def initialize_driver(useProxy=False):

    username = "spvl9pit6c"
    password = "mPmj3S1u7c2qSGa~bb"
    endpoint = "de.smartproxy.com"
    port = "20000"

    chrome_options = webdriver.ChromeOptions()

    proxies_extension = proxies(username, password, endpoint, port)

    if useProxy:
        chrome_options.add_extension(proxies_extension)

    chrome_options.add_argument("--headless=new")
    # Füge die Parameter hinzu, um Optimierungs-Downloads zu deaktivieren
    chrome_options.add_argument(
        "--disable-features=OptimizationGuideModelDownloading,OptimizationHintsFetching,OptimizationTargetPrediction,OptimizationHints"
    )

    chrome = webdriver.Chrome(
        service=Service(ChromeDriverManager().install()), options=chrome_options
    )

    return chrome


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


def extract_new_company_urls(driverWithProxy, visited_urls, last_entry_count):
    try:
        # Warte darauf, dass neue Einträge hinzugefügt werden
        WebDriverWait(driverWithProxy, 10).until(
            EC.presence_of_element_located(
                (
                    By.CSS_SELECTOR,
                    f"article.mod-Treffer:nth-child({last_entry_count + 1})",
                )
            )
        )

        # Hole nur die neuen Einträge
        new_entries = driverWithProxy.find_elements(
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


def load_more_entries(driverWithProxy):
    try:
        load_more_button = WebDriverWait(driverWithProxy, WAIT_TIMEOUT).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, "#mod-LoadMore--button"))
        )
        driverWithProxy.execute_script("arguments[0].click();", load_more_button)
        time.sleep(2)  # Kurze Wartezeit nach dem Klick
        logging.info("Mehr Einträge geladen.")
        return True
    except Exception as e:
        logging.info(
            "Keine weiteren Einträge zu laden oder Fehler beim Klicken auf 'Mehr anzeigen'. Beende die Suche in dieser Branche."
        )
        return False


def scrape_company_details(driverWithoutProxy, driverWithProxy, industry):
    visited_urls = set()  # Set zum Speichern der bereits besuchten URLs
    last_entry_count = 0  # Anzahl der bisher verarbeiteten Einträge

    driverWithProxy.get(f"https://www.gelbeseiten.de/suche/{industry}")
    logging.info(f"Branche: https://www.gelbeseiten.de/suche/{industry}")

    while True:
        time.sleep(1)  # Kurze Wartezeit, um sicherzustellen, dass die Seite geladen ist
        # Extrahiere nur neue URLs und Titel der Firmeneinträge
        new_company_urls, last_entry_count = extract_new_company_urls(
            driverWithProxy, visited_urls, last_entry_count
        )

        visit_pages_and_find_emails(driverWithoutProxy, new_company_urls, industry)

        # Überspringe das E-Mail-Scraping und drücke direkt "Mehr anzeigen"
        if not load_more_entries(driverWithProxy):
            break


# Die folgenden Funktionen bleiben im Code, werden aber momentan nicht aufgerufen.
def visit_pages_and_find_emails(driverWithoutProxy, urls, industry):
    for url, company_title in urls:
        if not visit_page_and_find_email(
            driverWithoutProxy, url, industry, company_title
        ):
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
    # Hole den gesamten Seitenquelltext
    page_source = driver.page_source
    # Verbessertes E-Mail-Muster mit alternativen Schreibweisen
    EMAIL_REGEX = (
        r"[a-zA-Z0-9._%+-]+(?:@|\(at\)|\[at\]|\s+at\s+)[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"
    )
    # Suche nach E-Mail-Adressen im Seitenquelltext
    emails = re.findall(EMAIL_REGEX, page_source, re.IGNORECASE)
    # Bereinige die gefundenen E-Mails
    cleaned_emails = [
        clean_email(email) for email in emails if "@" in clean_email(email)
    ]
    # Filtere leere oder unvollständige E-Mail-Adressen heraus
    valid_emails = [email for email in cleaned_emails if validate_email(email)]

    if valid_emails:
        return valid_emails[0]  # Gibt die erste gefundene valide E-Mail-Adresse zurück
    return None


def clean_email(email):
    # Bereinige alternative Schreibweisen von E-Mails
    email = re.sub(r"\s*\(at\)\s*", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\[at\]\s*", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\s+at\s+", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\(dot\)\s*", ".", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\[dot\]\s*", ".", email, flags=re.IGNORECASE)
    email = re.sub(r"\s+dot\s+", ".", email, flags=re.IGNORECASE)
    email = email.strip()  # Entferne führende und nachfolgende Leerzeichen
    return email


def validate_email(email):
    # Validiere die E-Mail-Adresse mit einem strikteren Muster
    VALID_EMAIL_REGEX = r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$"
    return re.match(VALID_EMAIL_REGEX, email) is not None


def print_company_details(company_title, email, industry):
    # Ausgabe der gefundenen Daten
    print(f"Unternehmens-Titel: {company_title}")
    print(f"E-Mail-Adresse: {email}")
    print(f"Branche: {industry}")


def scrape_all_industries():

    # Initialisiere den Proxy-Driver für das Scraping der URLs
    driver_with_proxy = initialize_driver(useProxy=True)
    # Initialisiere den Driver ohne Proxy für das Besuchen der Webseiten
    driver_without_proxy = initialize_driver(useProxy=False)

    testvar = 0
    for industry in INDUSTRIES:
        scrape_company_details(driver_without_proxy, driver_with_proxy, industry)

    logging.info("all genres finished. terminating")
    driver_with_proxy.quit()
    driver_without_proxy.quit()


if __name__ == "__main__":
    scrape_all_industries()

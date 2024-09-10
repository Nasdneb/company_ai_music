import logging
import time
import base64
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException
from webdriver_manager.chrome import ChromeDriverManager

# Logging-Konfiguration
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)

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

# WebDriver-Konfiguration
options = Options()
options.add_argument("--headless")  # Headless-Modus aktivieren
options.add_argument("--disable-gpu")  # Für Headless-Modus erforderlich
options.add_argument("--window-size=1920,1080")  # Fenstergröße im Headless-Modus
options.add_argument("--disable-extensions")  # Erweiterungen deaktivieren
options.add_argument("--no-sandbox")  # Sandbox deaktivieren
options.add_argument("--disable-dev-shm-usage")  # /dev/shm nicht verwenden
options.add_argument(
    "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/85.0.4183.121 Safari/537.36"
)
webdriver_service = Service(ChromeDriverManager().install())

WAIT_TIMEOUT = 20  # Timeout für WebDriverWait in Sekunden


def initialize_driver():
    return webdriver.Chrome(service=webdriver_service, options=options)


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


def print_company_details(company_title, website_url):
    # Ausgabe der Firmendaten in der Konsole
    print(f"Unternehmens-Titel: {company_title}")
    print(f"Website-URL: {website_url}")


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


def scrape_company_details(driver):
    company_details = []

    while True:
        time.sleep(1)  # Kurze Wartezeit, um sicherzustellen, dass die Seite geladen ist
        treffer_elements = driver.find_elements(By.CSS_SELECTOR, "article.mod-Treffer")
        logging.info(f"Gefundene Treffer-Elemente: {len(treffer_elements)}")

        for element in treffer_elements:
            try:
                company_title_element = element.find_element(
                    By.CSS_SELECTOR, "h2.mod-Treffer__name"
                )
                company_title = company_title_element.text.strip()
                logging.info(f"Unternehmens-Titel gefunden: {company_title}")

                website_button_element = element.find_elements(
                    By.CSS_SELECTOR, "span.mod-WebseiteKompakt__text"
                )

                if website_button_element:
                    # Extrahiere die base64-kodierte URL direkt aus dem 'data-webseiteLink'-Attribut
                    encoded_url = website_button_element[0].get_attribute(
                        "data-webseiteLink"
                    )
                    if encoded_url:
                        # Dekodiere die URL aus base64
                        website_url = base64.b64decode(encoded_url).decode("utf-8")
                        logging.info(
                            f"Website-URL direkt extrahiert und dekodiert: {website_url}"
                        )
                        print_company_details(company_title, website_url)
                        continue

            except Exception as e:
                # Erweitertes Logging des Fehlers
                logging.error(
                    f"Fehler bei der Verarbeitung des Eintrags: {str(e)}", exc_info=True
                )
                # Fortfahren mit dem nächsten Eintrag
                continue

        try:
            # Mehr Einträge laden
            load_more_button = driver.find_element(
                By.CSS_SELECTOR, "#mod-LoadMore--button"
            )
            driver.execute_script("arguments[0].click();", load_more_button)
            logging.info("Mehr Einträge geladen.")
        except Exception as e:
            logging.info(
                "Keine weiteren Einträge zu laden. Beende die Suche in dieser Branche."
            )
            break

    return company_details


def scrape_all_industries():
    driver = initialize_driver()
    for industry in INDUSTRIES:
        if search_industry(driver, industry):
            scrape_company_details(driver)
        else:
            logging.error(f"Suche fehlgeschlagen für Branche: {industry}")
            break

    driver.quit()


if __name__ == "__main__":
    scrape_all_industries()

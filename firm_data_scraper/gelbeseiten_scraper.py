import logging
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager
import time

# Logging-Konfiguration
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)

# Basis-URL
BASE_URL = "https://www.gelbeseiten.de/suche/fris%C3%B6r/deutschland"
WAIT_TIMEOUT = 10  # Timeout für WebDriverWait in Sekunden

# WebDriver-Konfiguration
options = Options()
options.add_argument("--headless")  # Headless-Modus aktivieren
options.add_argument("--disable-gpu")  # Für Headless-Modus erforderlich
options.add_argument("--window-size=1920,1080")  # Fenstergröße im Headless-Modus
options.add_argument("--disable-extensions")  # Erweiterungen deaktivieren
options.add_argument("--no-sandbox")  # Sandbox deaktivieren
options.add_argument("--disable-dev-shm-usage")  # /dev/shm nicht verwenden
webdriver_service = Service(ChromeDriverManager().install())


def initialize_driver():
    return webdriver.Chrome(service=webdriver_service, options=options)


def get_company_details(driver, treffer_element):
    try:
        # Unternehmens-Titel scrapen
        company_title_element = treffer_element.find_element(
            By.CSS_SELECTOR, "h2.mod-Treffer__name"
        )
        company_title = company_title_element.text.strip()
        logging.info(f"Unternehmens-Titel gefunden: {company_title}")

        # Website-Button per JavaScript klicken
        website_button_element = treffer_element.find_element(
            By.CSS_SELECTOR, "span.mod-WebseiteKompakt__text"
        )
        driver.execute_script("arguments[0].click();", website_button_element)
        logging.info("Website-Button geklickt")

        # Auf neues Fenster warten und wechseln
        WebDriverWait(driver, WAIT_TIMEOUT).until(EC.number_of_windows_to_be(2))
        new_window_handle = [
            window
            for window in driver.window_handles
            if window != driver.current_window_handle
        ][0]
        driver.switch_to.window(new_window_handle)

        # URL der neuen Seite erfassen
        website_url = driver.current_url
        logging.info(f"Website-URL gefunden: {website_url}")

        # Fenster schließen und zum Hauptfenster zurückkehren
        driver.close()
        driver.switch_to.window(driver.window_handles[0])

        return company_title, website_url

    except Exception as e:
        logging.error(f"Fehler bei Treffer-ID: {e}")
        return None, None


def scrape_page():
    company_details = []
    driver = initialize_driver()
    driver.get(BASE_URL)
    logging.info(f"Webseite geladen: {BASE_URL}")

    # Alle Treffer-Elemente auf der Seite sammeln
    treffer_elements = driver.find_elements(By.CSS_SELECTOR, "article.mod-Treffer")
    logging.info(f"Gefundene Treffer-Elemente: {len(treffer_elements)}")

    for element in treffer_elements:
        result = get_company_details(driver, element)
        if result:
            company_details.append(result)
        time.sleep(1)  # Kurze Pause zwischen den Anfragen, um Ressourcen zu schonen

    driver.quit()
    return company_details


if __name__ == "__main__":
    results = scrape_page()
    for company_title, website_url in results:
        if company_title and website_url:
            print(f"Unternehmens-Titel: {company_title}")
            print(f"Website-URL: {website_url}")
        else:
            print("Daten konnten nicht abgerufen werden.")

import pprint
import requests
import os
import os
import time
import logging
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from webdriver_manager.chrome import ChromeDriverManager

# Proxy-Konfiguration
host = "brd.superproxy.io"
port = 22225
username = "brd-customer-hl_77b8b326-zone-residential_proxy1"
password = "nmd20688au6x"
proxy_url = f"http://{username}:{password}@{host}:{port}"

# Logging-Konfiguration
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
)

# Pfad zum Zertifikat (im selben Verzeichnis wie das Skript)
cert_path = os.path.join(os.path.dirname(__file__), "ca.crt")

# Chrome Optionen konfigurieren
options = Options()
options.add_argument("--headless")  # Headless-Modus aktivieren, falls gewünscht
options.add_argument("--disable-gpu")
options.add_argument("--window-size=1920,1080")
options.add_argument("--ignore-certificate-errors")  # Zertifikatsfehler ignorieren
options.add_argument("--allow-insecure-localhost")  # Erlaubt unsichere Verbindungen
options.add_argument(
    f"--ignore-certificate-errors-spki-list={cert_path}"
)  # Importiere das Zertifikat
options.add_argument("--disable-extensions")
options.add_argument("--no-sandbox")
options.add_argument("--disable-dev-shm-usage")
options.add_argument(
    "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/85.0.4183.121 Safari/537.36"
)
options.add_argument(f"--proxy-server={proxy_url}")

# Initialisiere den WebDriver
webdriver_service = Service(ChromeDriverManager().install())
driver = webdriver.Chrome(service=webdriver_service, options=options)

try:
    # Beispiel für einen Test, um sicherzustellen, dass der Proxy funktioniert
    driver.get("https://www.gelbeseiten.de/")
    logging.info(f"Webseite geladen: {driver.current_url}")
    time.sleep(3)  # Wartezeit, um die Seite vollständig zu laden
except Exception as e:
    logging.error(f"Fehler beim Laden der Seite: {e}")
finally:
    driver.quit()

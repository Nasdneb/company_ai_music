from . import email_helper
import re
import requests

import os

import configparser
import logging

import codecs


config_path = os.path.join("firm_data_scraper", "oertliche_config.ini")
config = configparser.ConfigParser()

try:
    config.read(config_path)
    WAIT_TIMEOUT = config.getint("settings", "wait_timeout")
    EXCLUDED_FRANCHISES = config.get("excluded_franchises", "franchises").split(", ")


except FileNotFoundError:
    logging.error(f"Configuration file not found at {config_path}. Exiting.")
    exit(1)


def test_companies():
    test_list = [
        "DEICHMANN",  # Sollte True sein (enthält 'Aldi' als Wort)
        "SB Möbel Boss",  # Sollte False sein (enthält 'aldi' als Teilstring)
        "Domino's Pizza",  # Sollte True sein (enthält 'Lidl' als Wort)
        "SuperEdeka Markt",  # Sollte False sein (enthält 'Edeka' als Teilstring)
        "EDEKA Center Hamburg",  # Sollte True sein (enthält 'Edeka' als Wort)
        "Mannes Fliesen",
        "Hamburg Domino's Pizza",
        "Lidl",
        "ALDI SÜD",
    ]

    for item in test_list:
        excluded = should_exclude_company(item)
        print(f"'{item}' excluded: {excluded}\n")


def should_exclude_company(company_title):
    """
    Prüft, ob ein Firmenname in der Liste der ausgeschlossenen Franchises vorkommt.
    Der Franchise-Name muss als ganzes Wort erscheinen.
    """
    normalized_company_title = normalize_string(company_title)

    for franchise in EXCLUDED_FRANCHISES:
        normalized_franchise = normalize_string(franchise)
        # Escape Sonderzeichen und verwende Wortgrenzen, um den Franchise-Namen als ganzes Wort zu prüfen
        regex = rf"\b{re.escape(normalized_franchise)}\b"
        result = re.search(regex, normalized_company_title)
        if result:
            return True
    return False


def normalize_string(s):
    """
    Normalisiert den gegebenen String:
    - Wandelt in Kleinbuchstaben um
    - Ersetzt Bindestriche durch Leerzeichen
    - Ersetzt mehrere Leerzeichen durch ein einziges Leerzeichen
    - Entfernt führende und nachfolgende Leerzeichen
    """
    return re.sub(r"[\s-]+", " ", s.strip().lower())


def find_email_on_page(page_source, old_email=None):
    EMAIL_REGEX = (
        r"[a-zA-Z0-9._%+-]+(?:@|\(at\)|\[at\]|\s+at\s+)[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}"
    )
    emails = re.findall(EMAIL_REGEX, page_source, re.IGNORECASE)

    # Clean emails and decode if necessary
    cleaned_emails = []
    for email in emails:
        cleaned_email = email_helper.clean_email(email)
        if email_helper.is_rot13_encoded(email):
            cleaned_email = codecs.decode(email, "rot_13")
        cleaned_emails.append(cleaned_email)

    # Filter valid emails
    valid_emails = [
        email
        for email in cleaned_emails
        if email_helper.is_email_valid(email)
        and (old_email is None or email != old_email)
    ]

    return valid_emails[0] if valid_emails else None


def visit_page_and_find_email(url, company_title, old_email=None):
    try:
        logging.info(f"Looking for email on company url: {url}")
        header = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/58.0.3029.110 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9",  # Nur HTML anfordern
            "Accept-Encoding": "gzip, deflate",
        }
        response = requests.get(url, timeout=WAIT_TIMEOUT, headers=header)
        email = find_email_on_page(response.text, old_email)

        if not email:
            subpages = ["impressum", "impressum.html", "kontakt", "kontakt.html"]
            for subpage in subpages:
                subpage_url = f"{url.rstrip('/')}/{subpage}"
                try:
                    # logging.info(f"Visiting subpage: {subpage_url}")
                    sub_response = requests.get(
                        subpage_url, timeout=WAIT_TIMEOUT, headers=header
                    )
                    email = find_email_on_page(sub_response.text, old_email)
                    if email:
                        break
                except requests.RequestException as e:
                    logging.error(f"Error visiting subpage {subpage_url}: {e}")

        if email:
            logging.info(f"Email found for {company_title}: {email}")
        else:
            logging.info(f"No email address found for: {company_title}")

        return email

    except requests.RequestException as e:
        logging.error(f"Error visiting website {url}: {e}")
        return None

import imaplib
import email
from email.header import decode_header
import html2text
import re

import os

# IMAP-Server-Konfiguration
IMAP_SERVER = os.getenv("IMAP_SERVER", "imap.hostinger.com")
IMAP_PORT = int(os.getenv("IMAP_PORT", "993"))
USERNAME = os.getenv("IMAP_USERNAME", "")  # Deine E-Mail-Adresse
PASSWORD = os.getenv("IMAP_PASSWORD", "")  # Dein E-Mail-Passwort


# Verbindung zum IMAP-Server herstellen
def connect_to_mailbox():
    mail = imaplib.IMAP4_SSL(IMAP_SERVER, IMAP_PORT)
    mail.login(USERNAME, PASSWORD)
    return mail


# E-Mails mit spezifischem Betreff und Absender suchen
def search_emails(mail, subject_keyword, sender_email):
    mail.select("inbox")  # Posteingang auswählen
    status, messages = mail.search(
        None, f'(FROM "{sender_email}" SUBJECT "{subject_keyword}")'
    )
    email_ids = messages[0].split()
    return email_ids


# E-Mail-Text extrahieren
def extract_email_body(mail, email_id):
    status, data = mail.fetch(email_id, "(RFC822)")  # E-Mail abrufen
    for response_part in data:
        if isinstance(response_part, tuple):
            msg = email.message_from_bytes(response_part[1])
            # E-Mail-Inhalt verarbeiten
            if msg.is_multipart():
                for part in msg.walk():
                    content_type = part.get_content_type()
                    content_disposition = str(part.get("Content-Disposition"))
                    if (
                        content_type == "text/html"
                        and "attachment" not in content_disposition
                    ):
                        html_content = part.get_payload(decode=True).decode()
                        return html_content
            else:
                # Wenn die E-Mail nicht multipart ist
                content_type = msg.get_content_type()
                if content_type == "text/html":
                    return msg.get_payload(decode=True).decode()


# Variablen aus dem E-Mail-Text extrahieren
def extract_variables(email_text):
    # HTML zu Text konvertieren
    text_maker = html2text.HTML2Text()
    text_maker.ignore_links = True
    email_text = text_maker.handle(email_text)

    # Bereinigung: Entferne Markdown-Formatierungen wie `|` und überflüssige Leerzeichen
    email_text_cleaned = re.sub(r"[\|\\]", "", email_text).strip()

    # Betrag extrahieren
    amount_match = re.search(r"\+?\s*([\d.,]+)\s*€", email_text_cleaned)
    amount = amount_match.group(1) if amount_match else None

    # Absender extrahieren
    sender_match = re.search(r"von\s+\*\*([^*]+)\*\*", email_text_cleaned)
    sender = sender_match.group(1).strip() if sender_match else None

    # Beschreibung extrahieren
    description_match = re.search(
        r"\*\*Beschreibung:\*\*\s+_(.+?)_", email_text_cleaned
    )
    description = description_match.group(1).strip() if description_match else None

    return amount, sender, description


# Hauptprogramm
def main():
    mail = connect_to_mailbox()
    email_ids = search_emails(mail, "Neue Zahlung", "alexej.grohe@gmail.com")
    if not email_ids:
        print("Keine passenden E-Mails gefunden.")
        return

    for email_id in email_ids:
        email_text = extract_email_body(mail, email_id)
        if email_text:
            amount, sender, description = extract_variables(email_text)
            print(f"Betrag: {amount}")
            print(f"Absender: {sender}")
            print(f"Beschreibung: {description}")
            break  # Nur die erste passende E-Mail verarbeiten

    mail.logout()


if __name__ == "__main__":
    main()

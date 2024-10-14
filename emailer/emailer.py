import requests
import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from __future__ import print_function
import sib_api_v3_sdk
from sib_api_v3_sdk.rest import ApiException


# Funktion zum Lesen der HTML-Datei und Einfügen der Links
def read_html_template(template_path, probe_song_url, purchase_link):
    with open(template_path, "r", encoding="utf-8") as file:
        template = file.read()

    # Dynamische Links einsetzen
    template = template.replace("<?php echo $probe_song_url; ?>", probe_song_url)
    template = template.replace("<?php echo $purchase_link; ?>", purchase_link)

    return template


# E-Mail-Versandfunktion über die Mailgun API
def send_email_via_mailgun(
    to_email, subject, html_content, mailgun_domain, mailgun_api_key
):
    # Mailgun API URL
    api_url = f"https://api.mailgun.net/v3/{mailgun_domain}/messages"

    # Daten für die E-Mail
    data = {
        "from": f"Beatwizard <info@beatwizard.de>",  # Absenderadresse
        "to": to_email,
        "subject": subject,
        "html": html_content,
    }

    # API-Anfrage an Mailgun senden
    try:
        response = requests.post(api_url, auth=("api", mailgun_api_key), data=data)

        # Überprüfe, ob die Anfrage erfolgreich war
        if response.status_code == 200:
            print("E-Mail erfolgreich gesendet!")
        else:
            print(
                f"Fehler beim Senden der E-Mail: {response.status_code} {response.text}"
            )

    except Exception as e:
        print(f"Fehler beim Senden der E-Mail: {e}")


# Funktion zum Senden einer HTML-E-Mail
def send_html_email_via_smtp(
    from_email,
    to_email,
    subject,
    html_content,
    smtp_server,
    smtp_port,
    smtp_user,
    smtp_password,
):
    # Erstelle eine MIME-Multipart-Nachricht
    msg = MIMEMultipart()
    msg["From"] = from_email
    msg["To"] = to_email
    msg["Subject"] = subject

    # Füge den HTML-Inhalt der E-Mail hinzu
    msg.attach(MIMEText(html_content, "html"))

    try:
        # Verbinde dich mit dem SMTP-Server
        server = smtplib.SMTP(smtp_server, smtp_port)
        server.starttls()  # TLS-Verschlüsselung aktivieren
        server.login(smtp_user, smtp_password)  # Anmelden

        # E-Mail senden
        server.sendmail(from_email, to_email, msg.as_string())
        server.quit()

        print("HTML E-Mail erfolgreich gesendet!")
    except Exception as e:
        print(f"Fehler beim Senden der E-Mail: {e}")


if __name__ == "__main__":
    # SMTP-Konfiguration
    smtp_server = "smtp.eu.mailgun.org"  # Mailgun SMTP-Server
    smtp_port = 587  # Port für TLS (auch 25 oder 465 für SSL möglich)
    smtp_user = (
        "postmaster@mail.beatwizard.de"  # Dein SMTP-Benutzername (Mailgun Postmaster)
    )
    smtp_password = (
        "ae471c732cd9c1aedf4f3d1e66929012-5dcb5e36-73770b37"  # Dein SMTP-Passwort
    )

    # E-Mail-Parameter
    from_email = "info@beatwizard.de"  # Absenderadresse geändert zu info@beatwizard.de
    to_email = "alexej.grohe@gmail.com"  # Empfängeradresse
    subject = "Test E-Mail mit HTML Template von info@beatwizard.de"

    # Pfad zur HTML-Vorlage
    current_directory = os.path.dirname(os.path.abspath(__file__))
    template_path = os.path.join(
        current_directory, "email_templates", "anschreiben_email.html"
    )

    # Lese den HTML-Inhalt aus dem Template
    html_content = read_html_template(template_path)

    # Sende die HTML-E-Mail
    send_html_email_via_smtp(
        from_email,
        to_email,
        subject,
        html_content,
        smtp_server,
        smtp_port,
        smtp_user,
        smtp_password,
    )

import boto3
import os
import urllib.parse
from botocore.exceptions import NoCredentialsError, PartialCredentialsError

# SES Client erstellen
ses_client = boto3.client("ses", region_name="eu-north-1")  # Passe die Region an


# Funktion, um das HTML-Template zu laden und Platzhalter zu ersetzen
def load_template(template_path, replacements):
    with open(template_path, "r", encoding="utf-8") as file:
        template = file.read()

    # Platzhalter durch Werte ersetzen
    for key, value in replacements.items():
        template = template.replace(f"{{{{{key}}}}}", value)

    return template


# Pfad zum HTML-Template im Ordner email_templates
current_directory = os.path.dirname(os.path.abspath(__file__))  # Aktuelles Verzeichnis
html_template_path = os.path.join(
    current_directory, "email_templates", "anschreiben_email.html"
)
plaintext_template_path = os.path.join(
    current_directory, "email_templates", "anschreiben_email.txt"
)

company_id = "ede2daa1f2ac345435fe0f565c95af754"
# Deine E-Mail-Adressen als String
customer_email = "alexej.grohe@gmail.com"

# E-Mail-Adressen in eine Liste aufteilen
email_list = customer_email.split(",")
# Nur die erste E-Mail verwenden, da SES `Destination` eine Liste von `ToAddresses` erwartet
to_addresses = [email.strip() for email in email_list]

billing_company = "Beatwizard"
billing_industry = "Werbung"

# Dictionary für die Parameter
params = {
    "company_id": company_id,
    "billing_email": customer_email,
    "billing_company": billing_company,
    "billing_industry": billing_industry,
}

# Basis-URL
base_url = "https://beatwizard.de/checkout/"

# Erstelle die URL mit URL-Encoding
buy_url = f"{base_url}?{urllib.parse.urlencode(params)}"

# Dynamische Werte für das Template
replacements = {
    "test_song_url": buy_url,  # Link zu Version 1
    "buy_song_url": buy_url,  # Link zu Version 2
}

# Lade das HTML-Template und ersetze Platzhalter
html_content = load_template(html_template_path, replacements)
plaintext_content = load_template(plaintext_template_path, replacements)

# E-Mail-Parameter
subject = "Re: Find out your IPS (Inbox Placement Score)"
sender_email = "info@beatwizard.de"  # Verifizierte SES-Absenderadresse


# SES-E-Mail senden
def send_email_ses(
    to_addresses, subject, html_content, plaintext_content, sender_email
):
    try:
        response = ses_client.send_email(
            Source=sender_email,
            Destination={
                "ToAddresses": to_addresses,
            },
            Message={
                "Subject": {"Data": subject, "Charset": "UTF-8"},
                "Body": {
                    "Text": {"Data": plaintext_content, "Charset": "UTF-8"},
                    "Html": {"Data": html_content, "Charset": "UTF-8"},
                },
            },
        )
        print("E-Mail erfolgreich gesendet. Message ID:", response["MessageId"])
    except (NoCredentialsError, PartialCredentialsError) as e:
        print("Fehler bei der AWS-Authentifizierung:", e)
    except Exception as e:
        print("Fehler beim Senden der E-Mail:", e)


# Sende E-Mail über SES
send_email_ses(to_addresses, subject, html_content, plaintext_content, sender_email)

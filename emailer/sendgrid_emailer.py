import os
from dotenv import load_dotenv
import urllib.parse
from sendgrid import SendGridAPIClient
from sendgrid.helpers.mail import Mail, Email, Content, To, From, Header

# Relativer Pfad zu deinem Projektverzeichnis und der .env-Datei
current_dir = os.path.dirname(__file__)  # Verzeichnis des aktuellen Skripts
dotenv_path = os.path.join(current_dir, "sendgrid.env")

# Lade die Umgebungsvariablen aus der .env-Datei
load_dotenv(dotenv_path)
api_key = os.environ.get("SENDGRID_API_KEY")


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
# Deine E-Mail-Adresse
customer_email = "test-opmj17ckj@srv1.mail-tester.com"

# E-Mail-Adressen in eine Liste aufteilen (in diesem Fall eine Adresse)
to_addresses = [customer_email]

billing_company = "Beatwizard"
billing_industry = "Werbung"
excerpt_url = "https://song-excerpts.s3.eu-north-1.amazonaws.com/27fdc28a-d208-4cf9-ab0c-40bc4f1d0510_snippet_fade.mp3"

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
    "test_song_url": excerpt_url,  # Link zu Version 1
    "buy_song_url": buy_url,  # Link zu Version 2
}

# Lade das HTML- und Text-Template und ersetze Platzhalter
html_content = load_template(html_template_path, replacements)
plaintext_content = load_template(plaintext_template_path, replacements)

# E-Mail-Parameter
subject = "Wir haben ihre individuelle Firmenmusik für Sie gemacht"
sender_email = "info@beatwizard.de"  # Verifizierte Absenderadresse


# SendGrid-E-Mail senden
def send_email_sendgrid(
    to_addresses, subject, html_content, plaintext_content, sender_email
):
    try:
        # Erstelle das From- und To-Objekt und setze den Header
        from_email = From(sender_email)
        to_emails = [To(email) for email in to_addresses]

        # Erstelle die Mail mit HTML und Plaintext-Inhalt
        message = Mail(
            from_email=from_email,
            to_emails=to_emails,
            subject=subject,
            html_content=Content("text/html", html_content),
        )

        # Optional: Auch den Textinhalt hinzufügen
        message.add_content(Content("text/plain", plaintext_content))

        # API Key aus Umgebungsvariablen laden
        sg = SendGridAPIClient(api_key.strip())
        response = sg.send(message)
        print("E-Mail erfolgreich gesendet. Status Code:", response.status_code)
    except Exception as e:
        print(f"Fehler beim Senden der E-Mail: {str(e)}")


# Sende E-Mail über SendGrid
send_email_sendgrid(
    to_addresses, subject, html_content, plaintext_content, sender_email
)

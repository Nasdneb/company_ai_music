import re
import boto3
from boto3.dynamodb.conditions import Attr

# DynamoDB client initialisieren
dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table("company_info")

# Erweitertes Regex zum Ausschluss bekannter Dateiendungen und unerwünschter Domains
EMAIL_REGEX = r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.(?!jpg|jpeg|png|svg|gif|bmp|tiff|webp|css|js|html|pdf|woff|woff2|ttf|eot|ico|mp3|mp4|m4v|wav|flac|avi|mov|mkv|gif|psd|eps|ps|m4a|ogg|wmv|webm|sentry|wixpress|\d+|amazon|google|wordpress|min)[A-Za-z]{2,}\b"

# Zusätzliche unerwünschte Domains und Keywords
UNWANTED_DOMAINS = [
    "amazon.com",
    "google.com",
    "wordpress.com",
    "sentry-next.wixpress.com",
]

# Additional unwanted keywords and patterns
UNWANTED_KEYWORDS = [
    "api-services-support",
    "dpo",
    "swiper-bundle",
    "webmaster",
    "admin",
    "noreply",
    "no-reply",
    "postmaster",
    "sales",
    "billing",
    "abuse",
    "security",
    "spam",
]
LONG_ALPHA_NUMERIC_PATTERN = (
    r"^[a-f0-9]{20,}$"  # Regex to match long alphanumeric strings
)
FILE_LIKE_PATTERN = (
    r"@[A-Za-z0-9._%+-]+(\.min)?\.(js|css|html|svg|json)$"  # Match file-like patterns
)


def contains_unwanted_domain_or_keyword(email):
    """
    Überprüft, ob die E-Mail eine unerwünschte Domain oder unerwünschte Keywords enthält.
    """
    domain = email.split("@")[-1].lower()
    local_part = email.split("@")[0].lower()

    # Check for unwanted domains
    if any(domain.endswith(unwanted_domain) for unwanted_domain in UNWANTED_DOMAINS):
        return True

    # Check for unwanted keywords in the local part
    if any(keyword in local_part for keyword in UNWANTED_KEYWORDS):
        return True

    # Check if local part is a long alphanumeric string
    if re.match(LONG_ALPHA_NUMERIC_PATTERN, local_part):
        return True

    # Check for file-like patterns in the email
    if re.search(FILE_LIKE_PATTERN, email):
        return True

    return False


def caesar_shift_decode(email, shift=13):
    """
    Dekodiert eine E-Mail-Adresse, die mit einer Caesar-Verschiebung codiert wurde.
    Standardmäßig wird eine Verschiebung von 13 verwendet.
    """
    decoded_email = []
    for char in email:
        if "a" <= char <= "z":  # Kleinbuchstaben
            decoded_email.append(chr((ord(char) - ord("a") - shift) % 26 + ord("a")))
        elif "A" <= char <= "Z":  # Großbuchstaben
            decoded_email.append(chr((ord(char) - ord("A") - shift) % 26 + ord("A")))
        else:
            decoded_email.append(char)  # Andere Zeichen bleiben unverändert
    return "".join(decoded_email)


def is_email_filtered(email):
    """
    Prüft, ob die E-Mail den Filterkriterien entspricht.
    """
    # Check against extended regex for emails
    if not re.match(EMAIL_REGEX, email):
        return False
    if contains_unwanted_domain_or_keyword(email):
        return False
    return True


def clean_email(email):
    # Entferne spezifische Präfixe wie x22, y20, %20 am Anfang der E-Mail
    email = re.sub(
        r"^(x\d+|y\d+|%20)+", "", email
    )  # Entfernt nur spezielle Präfixe wie x22, y20, %20

    # Konvertiere verschiedene Schreibweisen von "at" und "dot" zu "@" und "."
    email = re.sub(r"\s*\(at\)\s*", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\[at\]\s*", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\s+at\s+", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\(dot\)\s*", ".", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\[dot\]\s*", ".", email, flags=re.IGNORECASE)
    email = re.sub(r"\s+dot\s+", ".", email, flags=re.IGNORECASE)

    # Entferne %20 am Anfang, falls noch vorhanden
    email = re.sub(r"^%20", "", email)

    return email.strip()


def fetch_emails_from_dynamodb():
    """
    Ruft E-Mails aus einer DynamoDB-Tabelle ab.
    """
    items = []
    response = table.scan()

    # Sammle alle Items, auch wenn mehrere Scan-Aufrufe nötig sind
    while True:
        items.extend(response["Items"])
        # Check if there's more data to fetch
        if "LastEvaluatedKey" in response:
            response = table.scan(ExclusiveStartKey=response["LastEvaluatedKey"])
        else:
            break

    return items


def count_items_with_company_title(table_name, company_title):
    # Erstelle eine DynamoDB Ressource
    dynamodb = boto3.resource("dynamodb")
    table = dynamodb.Table(table_name)

    # Scan die Tabelle mit einem Filter für company_title
    response = table.scan(FilterExpression=Attr("company_title").eq(company_title))

    # Anzahl der gefundenen Items
    count = response["Count"]

    # Überprüfe auf paginierte Ergebnisse (wenn mehr als 1 MB Daten)
    while "LastEvaluatedKey" in response:
        response = table.scan(
            FilterExpression=Attr("company_title").eq(company_title),
            ExclusiveStartKey=response["LastEvaluatedKey"],
        )
        count += response["Count"]

    return count


def filter_emails():
    """
    Filtert E-Mails aus der DynamoDB-Tabelle und gibt gefilterte E-Mails und die zugehörigen URLs zurück.
    """
    items = fetch_emails_from_dynamodb()
    filtered_emails = []

    # Gehe durch alle Einträge und prüfe die E-Mails
    for item in items:
        email = item.get("email")
        url = item.get("url")  # Nimm die URL aus dem Eintrag
        if email and not is_email_filtered(email):
            filtered_emails.append({"email": email, "url": url})

    # Ausgabe der gefilterten E-Mails mit den zugehörigen URLs
    for entry in filtered_emails:
        print(f"Gefilterte E-Mail: {entry['email']} | URL: {entry['url']}")

    print(f"Anzahl gefilterter E-Mails: {len(filtered_emails)}")

    return filtered_emails

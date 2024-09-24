import re
import boto3
from boto3.dynamodb.conditions import Attr
import csv
import codecs
from concurrent.futures import ProcessPoolExecutor, as_completed
from tqdm import tqdm

# DynamoDB client initialisieren
dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table("company_info")

# Angepasstes Regex für E-Mail-Adressen, das Umlaute, Bindestriche und längere Domains unterstützt
EMAIL_REGEX = r"\b[A-Za-z0-9äöüß._%+-]+@[A-Za-z0-9äöüß.–-]+\.(?!jpg|jpeg|png|svg|gif|bmp|tiff|webp|css|js|html|pdf|woff|woff2|ttf|eot|ico|mp3|mp4|m4v|wav|flac|avi|mov|mkv|gif|psd|eps|ps|m4a|ogg|wmv|webm|sentry|wixpress|\d+)[A-Za-zäöüß-]{2,}\b"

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
VALID_TLDS = [
    "com",
    "de",
    "net",
    "org",
    "co",
    "uk",
    "io",
    "app",
    "online",
    "biz",
    "info",
    "eu",
    "shop",
    "tv",
    "me",
    "us",
    "store",
    "tech",
    "website",
    "cloud",
    "media",
    "digital",
    "pro",
    "news",
    "ag",
    "company",
    "academy",
    "solutions",
    "systems",
    "design",
    "email",
    "engineering",
    "events",
    "finance",
    "graphics",
    "group",
    "marketing",
    "support",
    "ventures",
    "global",
    "partners",
    "software",
    "agency",
    "social",
    "community",
    "world",
]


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


def is_rot13_encoded(email):
    """
    Prüft, ob eine E-Mail ROT13-codiert ist, indem sie den Domain-Teil dekodiert
    und überprüft, ob das Ergebnis eine gültige Domainendung (z.B. .com) hat.
    """
    try:
        local_part, domain = email.split("@")
        decoded_domain = codecs.decode(domain, "rot_13")
        tld = decoded_domain.split(".")[-1]
        return tld in VALID_TLDS
    except:
        return False


def test_cleaner():
    emails = [
        "normal@example.com",
        "abezny@rknzcyr.pbz",
        "&quot;chrissa@coiffeur-kc.de; katarina@coiffeur-kc.de&quot;",
        "&quot;planungsbuero-eberlein@web.de; christoph-eberlein@gmx.de&quot;",
        "%20info@linder-stuckateur.de",
        "kontakt@schönhair.de",
        "Email:info@landschaftsbau-mueller.de",
    ]

    for email in emails:
        cleaned_email = clean_email(email)
        print(f"{email} -> {cleaned_email}")


def is_email_valid(email):
    """
    Prüft, ob die E-Mail den Filterkriterien entspricht.
    """
    # Check against extended regex for emails
    if not re.match(EMAIL_REGEX, email, re.IGNORECASE):
        return False
    if contains_unwanted_domain_or_keyword(email):
        return False
    return True


def clean_email(email):
    # Entferne spezifische Präfixe wie x22, y20, %20 am Anfang der E-Mail
    email = re.sub(
        r"^(x\d+|y\d+|%20)+", "", email
    )  # Entfernt nur spezielle Präfixe wie x22, y20, %20

    email = email.replace("&quot;", "")

    # Entferne 'Email:', 'E-Mail:', oder ähnliche Bezeichnungen
    email = re.sub(r"^(Email:|E-Mail:)", "", email, flags=re.IGNORECASE)

    # Konvertiere verschiedene Schreibweisen von "at" und "dot" zu "@" und "."
    email = re.sub(r"\s*\(at\)\s*", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\[at\]\s*", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\s+at\s+", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\(dot\)\s*", ".", email, flags=re.IGNORECASE)
    email = re.sub(r"\s*\[dot\]\s*", ".", email, flags=re.IGNORECASE)
    email = re.sub(r"\s+dot\s+", ".", email, flags=re.IGNORECASE)

    # Extrahiere die erste E-Mail-Adresse, falls mehrere durch Semikolon oder Komma getrennt sind
    email_list = re.split(r"[;,]", email)
    email = email_list[
        0
    ].strip()  # Nimm die erste Adresse und entferne führende/trailing Leerzeichen

    if is_rot13_encoded(email):
        email = codecs.decode(email, "rot_13")

    return email.strip()


def count_items_with_company_title(table_name, company_title):
    # Erstelle eine DynamoDB Ressource
    dynamodb = boto3.resource("dynamodb")
    table = dynamodb.Table(table_name)

    # Scan die Tabelle mit einem Filter für company_title
    response = table.scan(
        FilterExpression=Attr("company_title").contains(company_title)
    )

    # Anzahl der gefundenen Items
    count = response["Count"]

    # Überprüfe auf paginierte Ergebnisse (wenn mehr als 1 MB Daten)
    while "LastEvaluatedKey" in response:
        response = table.scan(
            FilterExpression=Attr("company_title").contains(company_title),
            ExclusiveStartKey=response["LastEvaluatedKey"],
        )
        count += response["Count"]

    return count


def get_filtered_emails(items):
    """
    Filtert E-Mails aus der DynamoDB-Tabelle und gibt gefilterte E-Mails und die zugehörigen URLs zurück.
    """

    filtered_emails = []
    # Extrahiere die E-Mails aus den Items
    emails = [item.get("email") for item in items]

    with ProcessPoolExecutor(max_workers=4) as executor:
        # Verwenden Sie executor.map für effiziente Multiprocessing-Verarbeitung
        valid_email_results = executor.map(is_email_valid, emails)

        # Ordne die Ergebnisse wieder den Items zu
        with tqdm(total=len(items), desc="Checke emails...") as pbar:
            for item, is_valid in zip(items, valid_email_results):
                if not is_valid:
                    filtered_emails.append(item)
                pbar.update(1)

    print(f"Anzahl gefilterter E-Mails: {len(filtered_emails)}")

    return filtered_emails

import re
import boto3
from boto3.dynamodb.conditions import Attr
import csv
import codecs
from concurrent.futures import ProcessPoolExecutor, as_completed
from tqdm import tqdm
from email_validator import validate_email, EmailNotValidError
from pyisemail import is_email
from enum import Enum
import requests

# DynamoDB client initialisieren
dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table("company_info")


# Fetch the public suffix list
def fetch_public_suffix_list():
    url = "https://publicsuffix.org/list/public_suffix_list.dat"
    response = requests.get(url)
    suffixes = []
    for line in response.text.splitlines():
        line = line.strip()
        # Ignore comments and empty lines
        if line and not line.startswith("//") and not line.startswith("!"):
            suffixes.append(line.lower())
    return suffixes


# Fetch and prepare the suffixes
suffixes = fetch_public_suffix_list()
# Sort suffixes by length in descending order to match longest TLDs first
suffixes.sort(key=len, reverse=True)

# Escape the suffixes for regex
escaped_suffixes = [re.escape(suffix) for suffix in suffixes]
# Build the pattern to match TLDs at the end of the domain, ensuring full label match
tld_pattern = r"^((?:[a-zA-Z0-9-]+\.)+)(" + "|".join(escaped_suffixes) + r")(.*?)$"
pattern = re.compile(tld_pattern, re.IGNORECASE)


class EmailErrorCode(Enum):
    INVALID_DOMAIN = 100
    INVALID_START = 101
    INVALID_ENCODING = 102
    INVALID_KEYWORD = 103
    VALID = 104
    INVALID_FORMAT = 105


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
    "au",
    "info",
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
    "at",
    "it",
    "nl",
    "in",
]

# TLD-Muster für bekannte TLDs
tld_pattern = "|".join([re.escape(tld) for tld in VALID_TLDS])

# TLD-Muster für allgemeine TLDs mit mindestens zwei Buchstaben und mehrteiligen TLDs
tld_pattern2 = r"[A-Za-z]{2,}(\.[A-Za-z]{2,})?"

# Korrigierter regulärer Ausdruck mit modifiziertem Negative Lookahead
EMAIL_REGEX = rf"(?!(?:[x%/]\d{{2}}))[A-Za-z0-9äöüß._%+-]+@(?:[A-Za-z0-9äöüß-]+\.)+({tld_pattern2})$"


# Define the list of keywords where numbers are not allowed before
EMAIL_LOCAL_KEYWORDS = ["email", "info", "kontakt", "hallo", "mail"]
local_part_pattern = "|".join([re.escape(local) for local in EMAIL_LOCAL_KEYWORDS])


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


def is_valid_tld(email):
    # Extrahiere den Domain-Teil (nach dem '@')
    domain = email.split("@")[-1]

    # Extrahiere die TLD ohne den Punkt davor
    tld_match = re.search(r"\.([A-Za-z]{2,}(?:\.[A-Za-z]{2,})?)$", domain)

    if tld_match:
        tld = tld_match.group(1).lower()  # TLD in Kleinbuchstaben umwandeln
        return tld in VALID_TLDS  # Prüfe, ob die TLD in der Liste der gültigen TLDs ist
    return False


def email_domain_check(email):
    try:
        validate_email(email)
        return True
    except EmailNotValidError as e:
        return False


def is_email_valid(email):
    """
    Prüft, ob die E-Mail den Filterkriterien entspricht.
    """

    domain_check_result = email_domain_check(email)

    # Splitte die E-Mail in Benutzerteil und Domainteil
    local_part, domain_part = email.split("@")

    # Prüfen, ob im Domainteil "www" vorkommt
    if "www" in domain_part:
        return False, EmailErrorCode.INVALID_DOMAIN
        # Prüfen, ob im Domainteil "www" vorkommt
    if "http" in domain_part:
        return False, EmailErrorCode.INVALID_DOMAIN

    if starts_with_invalid_sequence(email):
        # print(f"invalid start sequence false")
        return False, EmailErrorCode.INVALID_START

    # Check against extended regex for emails
    if not domain_check_result:
        # print(f"domain false")
        return False, EmailErrorCode.INVALID_DOMAIN
        # Check if numbers appear before certain keywords in the email
    """if has_characters_before_keywords(email):
        print(f"username false")
        return False"""
    if contains_unwanted_domain_or_keyword(email):
        # print(f"keyword false")
        return False, EmailErrorCode.INVALID_KEYWORD
    if is_rot13_encoded(email):
        # print(f"rot-13 false")
        return False, EmailErrorCode.INVALID_ENCODING

    return True, EmailErrorCode.VALID


def has_characters_before_keywords(email):
    """
    Prüft, ob im lokalen Teil der E-Mail-Adresse vor bestimmten Schlüsselwörtern Zeichen stehen.
    Gibt True zurück (ungültig), wenn vor dem Schlüsselwort Zeichen stehen.
    Gibt False zurück (gültig), wenn der lokale Teil genau mit dem Schlüsselwort beginnt oder das Schlüsselwort nicht enthält.
    """
    # Extrahiere den lokalen Teil vor dem '@'
    local_part = email.split("@")[0].lower()

    for keyword in EMAIL_LOCAL_KEYWORDS:
        keyword_lower = keyword.lower()
        if keyword_lower in local_part:
            if not local_part.startswith(keyword_lower):
                # Es stehen Zeichen vor dem Schlüsselwort
                return True  # Ungültig
    # Wenn kein Schlüsselwort gefunden wurde oder es am Anfang steht, ist die E-Mail gültig
    return False  # Gültig


def contains_invalid_sequences_before_keywords(email):
    """
    Prüft, ob ungültige Sequenzen vor bestimmten Schlüsselwörtern in der E-Mail-Adresse vorhanden sind.
    """
    # Extrahiere den Teil vor dem '@'
    local_part = email.split("@")[0].lower()

    # Liste der Muster, die wir vor den Schlüsselwörtern suchen
    invalid_patterns = [
        r"[0-9\-_]+",  # Zahlen, Bindestriche oder Unterstriche
        r"%[0-9A-Fa-f]{2}",  # Prozentzeichen gefolgt von zwei Hexadezimalziffern (z.B. %20)
        r"x[0-9A-Fa-f]{2}",  # 'x' gefolgt von zwei Hexadezimalziffern (z.B. x22)
    ]

    # Erstelle einen kombinierten regulären Ausdruck aus den Mustern
    invalid_sequence_regex = "|".join(invalid_patterns)

    for keyword in EMAIL_LOCAL_KEYWORDS:
        # Regex, um ungültige Sequenzen vor dem Schlüsselwort zu finden (case-insensitive)
        if re.search(
            rf"(?:{invalid_sequence_regex})+{re.escape(keyword)}",
            local_part,
            re.IGNORECASE,
        ):
            return True
    return False


def starts_with_invalid_sequence(email):
    """
    Prüft, ob die E-Mail-Adresse mit ungültigen Sequenzen wie 'x22' oder '%20' beginnt.
    """
    # Extrahiere den Teil vor dem '@'
    local_part = email.split("@")[0].lower()

    # Liste der ungültigen Sequenzen
    invalid_sequences = [
        r"%[0-9A-Fa-f]{2}",  # Prozentkodierungen, z.B. '%20'
        r"x[0-9A-Fa-f]{2}",  # 'x' gefolgt von zwei Hexadezimalziffern, z.B. 'x22'
        r"u00a0",
    ]

    # Kombiniere die Muster zu einem regulären Ausdruck
    invalid_sequence_regex = "|".join(invalid_sequences)

    # Überprüfe, ob der lokale Teil mit einer der ungültigen Sequenzen beginnt
    if re.match(rf"^(?:{invalid_sequence_regex})", local_part):
        return True
    return False


def generate_tld_combinations(tlds):
    combinations = set(tlds)
    for tld in tlds:
        parts = tld.split(".")
        for i in range(1, len(parts)):
            combinations.add(".".join(parts[i:]))
    return sorted(combinations, key=len, reverse=True)


def strip_extra_text(domain):
    # Handle email addresses
    if "@" in domain:
        local_part, domain_part = domain.rsplit("@", 1)
    else:
        local_part = ""
        domain_part = domain

    # Remove any trailing dots
    domain_part = domain_part.rstrip(".")

    match = pattern.match(domain_part)
    if match:
        # Extract the domain up to the end of the TLD
        cleaned_domain_part = match.group(1) + match.group(2)
        if local_part:
            return f"{local_part}@{cleaned_domain_part}"
        else:
            return cleaned_domain_part
    else:
        # No TLD match found at the end, return the original domain
        if local_part:
            return f"{local_part}@{domain_part}"
        else:
            return domain_part


def clean_email(email):
    # Remove leading and trailing whitespace
    email = email.strip()

    if is_rot13_encoded(email):
        return codecs.decode(email, "rot_13")

    # Convert representations of 'at' and 'dot' to '@' and '.'
    email = re.sub(r"\b(\(|\[)?at(\)|\])?\b", "@", email, flags=re.IGNORECASE)
    email = re.sub(r"\b(\(|\[)?dot(\)|\])?\b", ".", email, flags=re.IGNORECASE)

    """# Neue Logik: Entferne alles vor dem Schlüsselwort + '@'
    # Erstelle ein Regex-Muster, um 'keyword@' zu finden
    keywords_pattern = "|".join(re.escape(keyword) for keyword in EMAIL_LOCAL_KEYWORDS)
    pattern = rf".*({keywords_pattern}@)"

    # Suche nach dem Muster in der E-Mail
    match = re.search(pattern, email, flags=re.IGNORECASE)
    if match:
        # Schneide alles vor dem Schlüsselwort + '@' ab
        start_index = match.start(1)
        email = email[start_index:]
    else:
        # Wenn kein Schlüsselwort gefunden wurde, behalte die E-Mail unverändert
        pass"""

    # Split the email into username and domain parts
    if "@" in email:
        username, domain = email.split("@", 1)
    else:
        # If '@' is missing, return the original email
        return email

    # Replace HTML entities and URL-encoded characters
    username = username.replace("&quot;", "").replace('"', "").replace("%22", "")

    # Remove leading 'x22', '%22', or similar patterns
    username = re.sub(r"^(x|%)[0-9]{2}", "", username, flags=re.IGNORECASE)

    # Remove numbers, hyphens, or underscores only if they precede specific keywords
    username = re.sub(
        rf"^[0-9\-_]+(?={local_part_pattern})",
        "",
        username,
        flags=re.IGNORECASE,
    )

    # Remove 'Email:', 'E-Mail:', or similar labels
    username = re.sub(r"^(Email:|E-Mail:)", "", username, flags=re.IGNORECASE)

    # Prüfen, ob 'www' im Domainteil enthalten ist
    if "www" in domain:
        # Finde die Position von 'www' und schneide die Domain bis dorthin ab
        domain = domain.split("www")[0]
    if "http" in domain:
        # Finde die Position von 'www' und schneide die Domain bis dorthin ab
        domain = domain.split("http")[0]
    domain = strip_extra_text(domain)

    # Reassemble the cleaned email
    cleaned_email = f"{username}@{domain}"

    return cleaned_email.strip()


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
        validation_results = executor.map(is_email_valid, emails)

        # Ordne die Ergebnisse wieder den Items zu
        with tqdm(total=len(items), desc="Checke emails...") as pbar:
            for item, (is_valid, error_code) in zip(items, validation_results):
                if not is_valid:
                    # Füge den Error-Code dem Item hinzu, wenn die E-Mail ungültig ist
                    item["error_code"] = error_code
                    filtered_emails.append(item)
                pbar.update(1)

    print(f"Anzahl gefilterter E-Mails: {len(filtered_emails)}")

    return filtered_emails

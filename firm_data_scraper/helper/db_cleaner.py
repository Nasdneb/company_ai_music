from datetime import datetime
from urllib.parse import quote
import requests
from . import email_helper, scraper_helper, db_helper
from concurrent.futures import ProcessPoolExecutor
import concurrent.futures
import csv
from tqdm import tqdm
import os
import boto3

dynamodb = boto3.client("dynamodb")


def check_company(item):
    try:
        company_title = item.get("company_title")
        should_exclude = scraper_helper.should_exclude_company(company_title)
        return (item, should_exclude)
    except Exception as e:
        print(f"Fehler bei der Verarbeitung von {item}: {e}")
        return (item, False)  # Oder je nach Bedarf anpassen


def check_franchises(items):
    companies_to_delete = []
    good_companies = []

    total_items = len(items)

    # Extrahieren Sie die company_titles aus den items
    company_titles = [item.get("company_title") for item in items]

    with ProcessPoolExecutor(max_workers=4) as executor:
        # Verwenden Sie executor.map für effiziente Multiprocessing-Verarbeitung
        # Die Reihenfolge von 'items' und 'company_titles' ist gleich, daher können wir später die Ergebnisse zuordnen
        futures = executor.map(scraper_helper.should_exclude_company, company_titles)

        # Verwenden Sie tqdm für den Fortschrittsbalken
        with tqdm(total=total_items, desc="Verarbeite Unternehmen") as pbar:
            for item, should_exclude in zip(items, futures):
                if should_exclude:
                    companies_to_delete.append(item)
                else:
                    good_companies.append(item)
                pbar.update(1)

    return good_companies, companies_to_delete


def write_to_csv(filename, items, fields=[]):
    if not fields:  # Wenn fields leer ist, benutze alle Felder aus dem ersten Item
        fields = (
            items[0].keys() if items else []
        )  # Übernimm alle Keys, wenn Items vorhanden sind

    # Speichere die gefilterten E-Mails in 'franchises.csv'
    with open(f"{filename}.csv", mode="w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()  # Schreibe die Kopfzeile

        # Schreibe nur die gewünschten oder alle Felder
        filtered_items = [
            {field: item.get(field, "") for field in fields} for item in items
        ]
        writer.writerows(filtered_items)


def read_from_csv(filename):
    """
    Liest die CSV-Datei ein und gibt eine Liste von Items zurück.
    Gibt None zurück, wenn die Datei nicht existiert.
    """
    # Überprüfen, ob die Datei existiert
    current_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.abspath(
        os.path.join(current_dir, "../../")
    )  # Passe dies an, um zum Hauptverzeichnis zu gelangen

    file_path = os.path.join(project_root, f"{filename}.csv")

    if not os.path.exists(f"{filename}.csv"):
        return None

    items = []
    try:
        with open(f"{filename}.csv", mode="r", newline="", encoding="utf-8") as file:
            reader = csv.DictReader(file, delimiter=",")  # Verwende ',' als Delimiter
            for row in reader:
                items.append(
                    row
                )  # Jede Zeile ist jetzt ein Dictionary mit den richtigen Keys
        return items
    except FileNotFoundError:
        return None


def process_email(entry):
    """
    Diese Funktion verarbeitet einen Eintrag:
    - Bereinigt die E-Mail
    - Sucht nach besseren E-Mails, falls erforderlich
    - Gibt das Ergebnis als aktualisierten Eintrag zurück (ggf. mit einem Update der E-Mail oder für Löschung markiert)
    """
    email = entry["email"]
    cleaned_email = email_helper.clean_email(email)

    # Überprüfen, ob die E-Mail bereinigt wurde und gültig ist
    if email != cleaned_email:
        is_valid, error_code = email_helper.is_email_valid(cleaned_email)

        # Nur wenn die E-Mail wirklich gültig ist, wird sie in die Liste aufgenommen
        if is_valid:
            entry["email"] = cleaned_email
            return 1, [entry], [], []

    # Wenn keine bessere E-Mail gefunden wurde, füge das Unternehmen zur Löschliste hinzu
    return 0, [], [], [entry]

    # 2. Suche nach besseren E-Mails für jede gefilterte E-Mail
    """print(f"looking for better email: {entry.get('url')}")
    better_email = scraper_helper.visit_page_and_find_email(
        entry.get("url"), entry.get("company_title"), entry.get("email")

    if better_email:
        # Wenn eine bessere E-Mail gefunden wurde, aktualisiere den Eintrag
        entry["email"] = better_email
        return 1, [], [entry], []"""


def process_emails_in_parallel(filtered_emails):
    """
    Diese Funktion führt die Verarbeitung der E-Mails in mehreren Threads parallel aus
    und zeigt eine Fortschrittsanzeige (Progress Bar) mit tqdm an.
    """
    updated_count = 0
    cleaned_emails = []
    better_emails = []
    companies_to_delete = []

    # Initialisiere die Progress Bar mit der Anzahl der Einträge in filtered_emails
    with tqdm(
        total=len(filtered_emails), desc="E-Mails cleanen und bessere suchen..."
    ) as progress_bar:
        # Verwende ThreadPoolExecutor für Multithreading
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
            futures = [
                executor.submit(process_email, entry) for entry in filtered_emails
            ]

            # Sammle die Ergebnisse, während die Threads fertig werden
            for future in concurrent.futures.as_completed(futures):
                try:
                    (
                        result_updated_count,
                        result_cleaned_emails,
                        result_better_emails,
                        result_companies_to_delete,
                    ) = future.result(timeout=30)

                    # Sammle die Ergebnisse
                    updated_count += result_updated_count
                    cleaned_emails.extend(result_cleaned_emails)
                    better_emails.extend(result_better_emails)
                    companies_to_delete.extend(result_companies_to_delete)

                    # Aktualisiere die Progress Bar
                    progress_bar.update(1)
                except concurrent.futures.TimeoutError:
                    print(
                        "Ein Thread hat das Zeitlimit überschritten und wurde übersprungen."
                    )
                except Exception as e:
                    print(f"Ein Fehler ist aufgetreten: {str(e)}")

    return updated_count, cleaned_emails, better_emails, companies_to_delete


def filter_good_companies(items, franchises):
    """
    Filtert 'good_companies', indem alle Unternehmen entfernt werden, die in 'franchises' enthalten sind.
    """
    good_companies = [
        item for item in items if item.get("company_id") not in franchises
    ]
    return good_companies


def create_csvs(check_franchises=False):
    # scraper_helper.test_companies()
    # return

    updated_count = 0
    cleaned_emails = []
    better_emails = []
    companies_to_delete = []

    filtered_emails_filename = "filtered_emails"
    filtered_emails = read_from_csv(filtered_emails_filename)

    if not filtered_emails:
        # get filtered emails
        print("fetching db items...")

        items = db_helper.fetch_items_concurrently()

        # Sammle alle zu löschenden Einträge
        # Entferne unerwünschte Unternehmen und sammle die zu löschenden
        print("checking for franchises...")

        if check_franchises:
            # 1. Einlesen der CSV-Datei mit den Franchises
            franchise_filename = "filtered_franchises"
            companies_to_delete = read_from_csv(franchise_filename)
            if not companies_to_delete:
                good_companies, companies_to_delete = check_franchises(items)
                write_to_csv(franchise_filename, companies_to_delete)
            else:
                good_companies = filter_good_companies(items, companies_to_delete)
        else:
            good_companies = items

        print(f"{len(companies_to_delete)} franchises detected")

        print("checking for bad emails...")

        if not filtered_emails:
            filtered_emails = email_helper.get_filtered_emails(good_companies)
            write_to_csv(filtered_emails_filename, filtered_emails)

        print(f"found {len(filtered_emails)} bad emails")

    updated_count, cleaned_emails, better_emails, companies_to_delete = (
        process_emails_in_parallel(filtered_emails)
    )

    write_to_csv("cleaned_emails", cleaned_emails)
    write_to_csv("new_emails", better_emails)
    write_to_csv("companies_to_delete", companies_to_delete)

    # 3. Löschbare Unternehmen anzeigen
    print(f"Anzahl aktualisierter Unternehmen: {updated_count}")
    print(f"Anzahl gesäuberter emails: {len(cleaned_emails)}")


def update_email_status():
    delete_list = []
    update_list = []

    # Einlesen der CSV-Dateien
    # franchises = read_from_csv("filtered_franchises")
    # print(f"franchises: {len(franchises)}")
    # invalid = read_from_csv("company_info_invalid")
    # spam = read_from_csv("company_info_spamtrap")
    reject = read_from_csv("company_info_rejected")
    # abuse = read_from_csv("company_info_abuse")

    # print(f"invalid : {len(invalid)}")
    # print(f"spam : {len(spam)}")
    print(f"reject : {len(reject)}")
    # print(f"abuse : {len(abuse)}")

    # delete_list.extend(invalid)
    # delete_list.extend(spam)
    # delete_list.extend(abuse)

    # print(f"delete_list: {len(delete_list)}")

    """valid = read_from_csv("company_info_valid")
    catch_all = read_from_csv("company_info_catch_all")
    role_based = read_from_csv("company_info_donotmail")
    unknown = read_from_csv("company_info_unknown")

    print(f"valid: {len(valid)}")
    print(f"catch_all: {len(catch_all)}")
    print(f"role_based: {len(role_based)}")
    print(f"unknown: {len(unknown)}")

    update_list.extend(valid)
    update_list.extend(catch_all)
    update_list.extend(role_based)
    update_list.extend(unknown)"""

    # print(f"update_list: {len(update_list)}")

    # Progress Bar initialisieren
    total_tasks = len(update_list) + len(delete_list)
    with tqdm(total=total_tasks, desc="Datenbank aktualisieren") as progress_bar:

        # Parallele Updates mit ThreadPoolExecutor
        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
            # Update-E-Mails parallel ausführen
            update_futures = [
                executor.submit(
                    db_helper.update_email_status_in_db,
                    item.get("company_id"),
                    item.get("ZB Status"),
                    item.get("ZB Sub status"),
                    item.get("ZB Last Known Activity"),
                )
                for item in update_list
            ]

            # Löschungen parallel ausführen
            delete_futures = [
                executor.submit(db_helper.delete_item_in_db, item.get("company_id"))
                for item in delete_list
            ]

            # Löschungen parallel ausführen
            delete_futures = [
                executor.submit(
                    db_helper.delete_item_by_email, item.get("Email Address")
                )
                for item in reject
            ]

            # Warte auf abgeschlossene Tasks und aktualisiere die Progress Bar
            for future in concurrent.futures.as_completed(
                update_futures + delete_futures
            ):
                try:
                    future.result()  # Ruft das Ergebnis ab, um mögliche Ausnahmen auszulösen
                except Exception as e:
                    print(f"Ein Fehler ist aufgetreten: {e}")
                progress_bar.update(1)


def remove_duplicates():
    # Finde Duplikate
    duplicates = find_duplicates_across_segments()
    print(f"Gefundene Duplikate: {len(duplicates)}")

    # Frage den Benutzer, ob die Duplikate gelöscht werden sollen
    if duplicates:
        user_input = input(
            "Möchten Sie die gefundenen Duplikate löschen? (ja/nein): "
        ).lower()
        if user_input == "ja":
            delete_duplicates(duplicates)
        else:
            print("Löschvorgang abgebrochen.")
    else:
        print("Keine Duplikate gefunden. Keine Aktion erforderlich.")


# Abfrage durchführen, um alle Einträge mit einer bestimmten E-Mail zu finden
def scan_segment(segment, total_segments):
    """
    Führt einen segmentierten Scan für das angegebene Segment durch.
    """
    all_items = []
    scan_kwargs = {
        "TableName": "company_info",
        "IndexName": "email-index",
        "ProjectionExpression": "company_id, email",
        "Segment": segment,
        "TotalSegments": total_segments,
    }
    done = False
    start_key = None
    while not done:
        if start_key:
            scan_kwargs["ExclusiveStartKey"] = start_key
        response = dynamodb.scan(**scan_kwargs)
        all_items.extend(response.get("Items", []))
        start_key = response.get("LastEvaluatedKey", None)
        done = start_key is None

    segment_emails = {}
    for item in all_items:
        email = item["email"]["S"]
        company_id = item["company_id"]["S"]
        if email in segment_emails:
            segment_emails[email].append(company_id)
        else:
            segment_emails[email] = [company_id]
    return segment_emails


def find_duplicates_across_segments(total_segments=10):
    """
    Führt parallele Scans über alle Segmente durch und sucht Duplikate.
    """
    all_emails = {}
    duplicates = []

    with tqdm(
        total=total_segments, desc="Suche nach doppelten E-Mails"
    ) as progress_bar:
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=total_segments
        ) as executor:
            futures = {
                executor.submit(scan_segment, segment, total_segments): segment
                for segment in range(total_segments)
            }

            for future in concurrent.futures.as_completed(futures):
                segment_emails = future.result()
                for email, company_ids in segment_emails.items():
                    if email in all_emails:
                        all_emails[email].extend(company_ids)
                    else:
                        all_emails[email] = company_ids
                progress_bar.update(1)

    # Nachdem alle Segmente gescannt wurden, prüfen wir auf Duplikate
    for email, company_ids in all_emails.items():
        if len(company_ids) > 1:
            for company_id in company_ids:
                duplicates.append({"company_id": company_id, "email": email})

    return duplicates


# Lösche alle doppelten Einträge
def delete_single_item(company_id):
    """
    Löscht einen einzelnen Eintrag aus der DynamoDB-Tabelle.
    """
    try:
        dynamodb.delete_item(
            TableName="company_info", Key={"company_id": {"S": company_id}}
        )
        return True
    except Exception as e:
        print(f"Fehler beim Löschen von company_id: {company_id}, Fehler: {str(e)}")
        return False


def delete_duplicates(duplicates, max_workers=10):
    """
    Löscht die doppelten Einträge in DynamoDB parallel und zeigt eine Progress Bar.
    Erwartet eine Liste von Dictionaries, die 'company_id' und 'email' enthalten.
    """
    successful_deletions = 0

    with tqdm(total=len(duplicates), desc="Duplikate löschen") as progress_bar:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            # Extrahiere company_id aus jedem Dictionary und lösche es parallel
            futures = {
                executor.submit(delete_single_item, item["company_id"]): item
                for item in duplicates
            }

            for future in concurrent.futures.as_completed(futures):
                if future.result():
                    successful_deletions += 1
                progress_bar.update(1)

    print(f"Erfolgreich gelöschte Duplikate: {successful_deletions}")
    print(f"Fehlgeschlagene Löschvorgänge: {len(duplicates) - successful_deletions}")


def remove_attributes(attributes_to_delete):
    items = db_helper.fetch_items_concurrently()
    db_helper.clean_items_multithreaded(attributes_to_delete, items)
    print(f"finished removing attributes {attributes_to_delete}")


def main():

    # ids = [
    #     "ede2daa1f2ac345435fe0f565c95af754",
    #     "sjflsdjfklds8979sdf7798sdf798ds7f",
    #     "Jflsdlfjsd89u98sdfdsf980334lkjljf34j",
    # ]
    # items = db_helper.get_items_by_company_ids(ids)
    # write_to_csv("custom_items", result)

    items = db_helper.fetch_all_items(limit=40000)
    first_40k_items = [
        item
        for item in items
        if item.get("song1_id")
        and item["song1_id"] != "missing"
        and item.get("song_excerpt_url")
        and item["song_excerpt_url"] != "missing"
        and item.get("piapi_task_id")
    ]

    # filtered_items = [
    #     item
    #     for item in missing
    #     if item.get("song1_id")
    #     and item["song1_id"] != "missing"
    #     and item["song_excerpt_url"] == "missing"
    #     #   and item.get("piapi_task_id")
    # ]
    for item in first_40k_items:
        item["company_title"] = quote(item["company_title"], safe="")

    fields_to_write = [
        "company_id",
        "company_title",
        "industry",
        "email",
        "song_excerpt_url",
    ]

    write_to_csv("first_40", first_40k_items, fields_to_write)


def delete_songs_produced_after():
    # DynamoDB initialisieren
    dynamodb = boto3.resource("dynamodb")
    table = dynamodb.Table(
        "company_info"
    )  # Ersetze 'company_info' durch den Namen deiner Tabelle, falls nötig

    # Definiere das Filterdatum als Unix-Timestamp
    filter_date_str = "2024-11-15 10:51:33"
    filter_date = int(
        datetime.strptime(filter_date_str, "%Y-%m-%d %H:%M:%S").timestamp()
    )

    # Hole zunächst 80.000 Items aus der Datenbank
    items = db_helper.fetch_all_items(limit=80000)
    items_to_update = []

    # Filtere Items nach Timestamp und prüfe auf den gewünschten String
    for item in items:
        song_produced = item.get("song_produced", 0)

        # Prüfen, ob `song_produced` >= `filter_date`
        if song_produced >= filter_date:
            items_to_update.append(item["company_id"])

    print(f"found {len(items_to_update)} items")

    # Lösche die Attribute für alle gesammelten Items
    for company_id in items_to_update:
        table.update_item(
            Key={
                "company_id": company_id
            },  # Stelle sicher, dass 'company_id' korrekt ist
            UpdateExpression="REMOVE piapi_task_id, song1_id, song2_id, song_excerpt_url",
        )
        print(f"Unerwünschte Attribute für Item mit ID {company_id} gelöscht.")

    print("Bereinigung abgeschlossen.")


def clean_wrong_songtext():
    # DynamoDB initialisieren
    dynamodb = boto3.resource("dynamodb")
    table = dynamodb.Table(
        "company_info"
    )  # Ersetze 'company_info' durch den Namen deiner Tabelle, falls nötig

    # Definiere das Filterdatum als Unix-Timestamp
    filter_date_str = "2024-11-15 10:51:33"
    filter_date = int(
        datetime.strptime(filter_date_str, "%Y-%m-%d %H:%M:%S").timestamp()
    )

    # Hole zunächst 80.000 Items aus der Datenbank
    items = db_helper.fetch_all_items(limit=80000)
    items_to_update = []

    # Filtere Items nach Timestamp und prüfe auf den gewünschten String
    for item in items:
        song_produced = item.get("song_produced", 0)

        # Prüfen, ob `song_produced` >= `filter_date`
        if song_produced >= filter_date:
            piapi_task_id = item.get("piapi_task_id")

            if piapi_task_id:
                # Anfrage an die PiAPI mit x-api-key Header
                api_url = f"https://api.piapi.ai/api/suno/v1/lyrics/{piapi_task_id}"
                headers = {
                    "x-api-key": "REMOVED_PIAPI_KEY"
                }
                api_response = requests.get(api_url, headers=headers)

                if api_response.status_code == 200:
                    response_data = api_response.json()

                    # Prüfe, ob "Hier ist der Songtext" oder "Hier ist der Song" im Antworttext enthalten ist
                    input_text = response_data.get("data", {}).get("input", "")
                    if (
                        "Hier ist der Songtext" in input_text
                        or "Hier ist der Song" in input_text
                    ):
                        # Füge das Item zur Liste der zu aktualisierenden Items hinzu
                        items_to_update.append(item["company_id"])
                else:
                    print(
                        f"Fehler beim Abrufen der API für Task ID {piapi_task_id}. Statuscode: {api_response.status_code}"
                    )

    # Lösche die Attribute für alle gesammelten Items
    for company_id in items_to_update:
        table.update_item(
            Key={
                "company_id": company_id
            },  # Stelle sicher, dass 'company_id' korrekt ist
            UpdateExpression="REMOVE piapi_task_id, song1_id, song2_id, song_excerpt_url",
        )
        print(f"Unerwünschte Attribute für Item mit ID {company_id} gelöscht.")

    print("Bereinigung abgeschlossen.")


if __name__ == "__main__":
    main()

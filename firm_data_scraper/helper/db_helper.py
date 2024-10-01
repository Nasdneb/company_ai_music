from . import email_helper, scraper_helper
import boto3
import concurrent.futures
from tqdm import tqdm
from boto3.dynamodb.conditions import Key

# Anzahl der Threads/Segmente, die parallelisiert werden
TOTAL_SEGMENTS = 10

# DynamoDB client initialisieren
dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table("company_info")


def update_email_in_db(company_id, new_email):
    """
    Aktualisiert die E-Mail in der DynamoDB-Tabelle.
    """
    response = table.update_item(
        Key={"company_id": company_id},
        UpdateExpression="set email = :e",
        ExpressionAttributeValues={":e": new_email},
        ReturnValues="UPDATED_NEW",
    )
    return response


def update_email_status_in_db(
    company_id, email_status, sub_status, last_known_activity
):
    """
    Aktualisiert den E-Mail Status und den Sub-Status in der DynamoDB-Tabelle.
    """
    response = table.update_item(
        Key={"company_id": company_id},
        UpdateExpression="set email_status = :e, email_sub_status = :s, last_known_activity = :l",
        ExpressionAttributeValues={
            ":e": email_status,
            ":s": sub_status,
            ":l": last_known_activity,
        },
        ReturnValues="UPDATED_NEW",
    )
    return response


def delete_item_in_db(company_id):
    """
    Löscht ein Item basierend auf company_id in der DynamoDB-Tabelle.
    """
    response = table.delete_item(Key={"company_id": company_id})
    return response


def delete_item_by_email(email):
    """
    Löscht ein Item basierend auf der E-Mail-Adresse mithilfe der GSI.
    """
    # Schritt 1: Abrufen des Items mithilfe des Email-GSI
    response = table.query(
        IndexName="email-index",  # Der Name des GSI, der für die E-Mail-Adresse definiert ist
        KeyConditionExpression=Key("email").eq(email),
    )

    # Überprüfen, ob das Item existiert
    items = response.get("Items", [])
    if not items:
        print(f"Kein Item mit der E-Mail-Adresse {email} gefunden.")
        return None

    # Schritt 2: Löschen des Items basierend auf company_id (Primärschlüssel)
    company_id = items[0][
        "company_id"
    ]  # Nehme an, dass company_id der Primärschlüssel ist
    delete_response = table.delete_item(Key={"company_id": company_id})

    return delete_response


def fetch_segment(segment, total_segments):
    """
    Führt den Scan eines bestimmten Segments in der DynamoDB-Tabelle durch.
    Verwendet ProjectionExpression und FilterExpression, um nur die benötigten Daten abzurufen.
    """
    items = []

    # Expression Attribute Names, um reservierte Schlüsselwörter wie "url" zu umgehen
    expression_attribute_names = {
        "#email": "email",
        "#url": "url",
        "#company_id": "company_id",
        "#company_title": "company_title",
    }

    response = table.scan(
        Segment=segment,
        TotalSegments=total_segments,
        ProjectionExpression="#email, #url, #company_id, #company_title",  # Platzhalter für reservierte Namen
        ExpressionAttributeNames=expression_attribute_names,  # Zuordnung der Platzhalter
    )

    while True:
        items.extend(response["Items"])
        if "LastEvaluatedKey" in response:
            response = table.scan(
                Segment=segment,
                TotalSegments=total_segments,
                ExclusiveStartKey=response["LastEvaluatedKey"],
                ProjectionExpression="#email, #url, #company_id, #company_title",
                ExpressionAttributeNames=expression_attribute_names,  # Zuordnung der Platzhalter
            )
        else:
            break

    return items


def fetch_items_concurrently(total_segments=TOTAL_SEGMENTS):
    """
    Führt parallelisierte Scans durch und sammelt die Ergebnisse aus allen Segmenten.
    """
    items = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=total_segments) as executor:
        # Starte parallele Scans für jedes Segment
        future_to_segment = {
            executor.submit(fetch_segment, segment, total_segments): segment
            for segment in range(total_segments)
        }
        # Sammle die Ergebnisse, sobald sie fertig sind
        with tqdm(total=204800, desc="Hole items...") as pbar:
            for future in concurrent.futures.as_completed(future_to_segment):
                items.extend(future.result())
                pbar.update(len(future.result()))
    return items

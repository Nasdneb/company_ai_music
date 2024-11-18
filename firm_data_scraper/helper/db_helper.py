import boto3
import concurrent.futures
from tqdm import tqdm
from boto3.dynamodb.conditions import Key
from concurrent.futures import ThreadPoolExecutor, as_completed
from boto3.dynamodb.types import TypeDeserializer

# Anzahl der Threads/Segmente, die parallelisiert werden
TOTAL_SEGMENTS = 10

deserializer = TypeDeserializer()

# DynamoDB client initialisieren
dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table("company_info")


def deserialize_dynamodb_item(item):
    # Wandelt ein DynamoDB Item in ein natives Python-Dictionary um
    return {k: deserializer.deserialize(v) for k, v in item.items()}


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


# Item anhand eines Attributs scannen
def scan_item_by_attribute(attribute_name, attribute_value):
    try:
        response = table.scan(
            FilterExpression=boto3.dynamodb.conditions.Attr(attribute_name).contains(
                attribute_value
            )
        )
        return response.get(
            "Items"
        )  # Liste der gefundenen Items oder leer, falls nichts gefunden
    except Exception as e:
        print(f"Fehler bei der Abfrage: {e}")
        return []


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


def remove_attributes(item, attributes_to_remove):
    # Nutze den Schlüssel des Items (z.B. company_id oder einen anderen Primärschlüssel)
    key = {
        "company_id": item["company_id"]
    }  # Passe den Primärschlüssel an deine Tabelle an

    update_expression = "REMOVE " + ", ".join(
        [f"#{attr}" for attr in attributes_to_remove]
    )
    expression_attribute_names = {f"#{attr}": attr for attr in attributes_to_remove}

    try:
        table.update_item(
            Key=key,
            UpdateExpression=update_expression,
            ExpressionAttributeNames=expression_attribute_names,
        )
    except Exception as e:
        print(
            f"Fehler beim Löschen der Attribute für company_id: {item['company_id']}: {e}"
        )


def get_items_by_company_ids(company_ids):
    try:
        table_name = "company_info"

        # BatchGetItem-Abfrage erstellen
        keys = [{"company_id": company_id} for company_id in company_ids]

        # Aufruf von BatchGetItem
        response = dynamodb.batch_get_item(RequestItems={table_name: {"Keys": keys}})

        # Gefundene Items
        raw_items = response["Responses"].get(table_name, [])

        return raw_items

    except Exception as e:
        print(f"Fehler bei der Abfrage: {e}")
        return []


def clean_items_multithreaded(attributes_to_remove, items, max_workers=10):
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        # Nutze tqdm für den Fortschrittsbalken
        futures = [
            executor.submit(remove_attributes, item, attributes_to_remove)
            for item in items
        ]

        with tqdm(total=len(futures)) as pbar:
            for future in as_completed(futures):
                result = future.result()
                pbar.update(1)  # Fortschrittsanzeige aktualisieren


def fetch_segment(segment, total_segments):
    """
    Führt einen Scan für ein bestimmtes Segment durch und beginnt optional ab einer bestimmten company_id,
    wobei der Startschlüssel nur im ersten Segment gesetzt wird.
    """
    table = dynamodb.Table("company_info")
    scan_kwargs = {
        "Segment": segment,
        "TotalSegments": total_segments,
    }

    response = table.scan(**scan_kwargs)
    items = response.get("Items", [])

    # Weiter scannen, wenn weitere Seiten vorhanden sind
    while "LastEvaluatedKey" in response:
        # Aktualisiere `scan_kwargs` mit dem neuen Startschlüssel
        scan_kwargs["ExclusiveStartKey"] = response["LastEvaluatedKey"]
        response = table.scan(**scan_kwargs)
        items.extend(response.get("Items", []))

    return items


def fetch_items_concurrently(total_segments=TOTAL_SEGMENTS, limit=None):
    """
    Führt parallelisierte Scans durch und sammelt die Ergebnisse aus allen Segmenten,
    bis das angegebene Limit erreicht ist, wobei die Reihenfolge der Items beibehalten wird.
    """
    items = []
    segment_results = [None] * total_segments  # Ergebnisse nach Segment speichern

    with concurrent.futures.ThreadPoolExecutor(max_workers=total_segments) as executor:
        # Starte parallele Scans für jedes Segment und übergebe start_company_id
        future_to_segment = {
            executor.submit(fetch_segment, segment, total_segments): segment
            for segment in range(total_segments)
        }

        # Fortschrittsanzeige
        with tqdm(total=limit if limit else 160779, desc="Hole items...") as pbar:
            for future in concurrent.futures.as_completed(future_to_segment):
                segment = future_to_segment[
                    future
                ]  # Zu welchem Segment gehört das Future
                result = future.result()
                segment_results[segment] = (
                    result  # Ergebnis im entsprechenden Segment speichern
                )
                pbar.update(len(result))

                # Gesamte Items zusammenfassen und kürzen, falls Limit erreicht wurde
                items = [
                    item
                    for segment_items in segment_results
                    if segment_items
                    for item in segment_items
                ]
                if limit and len(items) >= limit:
                    items = items[:limit]
                    break

    return items[:limit] if limit else items


def fetch_all_items(limit=None, start_company_id=None):
    """Holt alle Items aus DynamoDB und beginnt optional ab start_company_id."""
    items = []
    scan_kwargs = {}

    # Setze den Startschlüssel, wenn vorhanden
    if start_company_id:
        scan_kwargs["ExclusiveStartKey"] = {"company_id": start_company_id}

    # Abrufen aller Einträge
    with tqdm(total=limit if limit else 100000, desc="Lade Items") as pbar:
        while True:
            response = table.scan(**scan_kwargs)
            items.extend(response.get("Items", []))
            pbar.update(len(response.get("Items", [])))

            # Abbruch, wenn das Limit erreicht ist
            if limit and len(items) >= limit:
                items = items[:limit]
                break

            # Fortsetzen, falls weitere Seiten vorhanden sind
            if "LastEvaluatedKey" in response:
                scan_kwargs["ExclusiveStartKey"] = response["LastEvaluatedKey"]
            else:
                break

    return items

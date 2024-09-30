import boto3
import requests
import json
from concurrent.futures import ThreadPoolExecutor, as_completed

# DynamoDB und S3 initialisieren
dynamodb = boto3.resource("dynamodb")
s3 = boto3.client("s3")

# Globale Variablen
table_name = "company_info"
s3_bucket_name = "your-s3-bucket-name"
progress_file = "songs_progress.json"
num_workers = 10


# Lade Fortschritt
def load_progress():
    try:
        with open(progress_file, "r") as file:
            progress_data = json.load(file)
            return progress_data.get("last_company_id", None)
    except FileNotFoundError:
        return None


# Speichere Fortschritt
def save_progress(last_company_id):
    with open(progress_file, "w") as file:
        json.dump({"last_company_id": last_company_id}, file)


# Musik generieren und in DynamoDB speichern
def generate_and_store_music(entry):
    try:
        prompt = f"Custom prompt for {entry['company_name']}"
        tags = entry.get("tags", "default_tag")
        title = entry.get("title", "default_title")

        # Musikproduktion über Suno API
        song_ids = generate_music(
            prompt, tags, title, make_instrumental=False, wait_audio=True
        )

        if song_ids:
            # Speichere Songs in S3 und DynamoDB
            song_full_url1 = upload_to_s3(song_ids[0])
            song_full_url2 = upload_to_s3(song_ids[1])

            update_dynamodb(entry["company_id"], song_full_url1, song_full_url2)

            # Fortschritt speichern
            save_progress(entry["company_id"])

    except Exception as e:
        print(f"Fehler bei der Verarbeitung von {entry['company_id']}: {e}")


# S3 Upload
def upload_to_s3(song_id):
    song_url = f"https://cdn1.suno.ai/{song_id}.mp3"
    response = requests.get(song_url)

    if response.status_code == 200:
        s3_key = f"songs/{song_id}.mp3"
        s3.put_object(Bucket=s3_bucket_name, Key=s3_key, Body=response.content)
        return f"s3://{s3_bucket_name}/{s3_key}"
    else:
        raise Exception(f"Failed to download song {song_id}")


# DynamoDB-Update
def update_dynamodb(company_id, song_full_url1, song_full_url2):
    table = dynamodb.Table(table_name)
    table.update_item(
        Key={"company_id": company_id},
        UpdateExpression="SET song_full_url1 = :url1, song_full_url2 = :url2",
        ExpressionAttributeValues={":url1": song_full_url1, ":url2": song_full_url2},
    )


# DynamoDB Batch-Lesen mit ExclusiveStartKey
def fetch_companies_from_dynamodb(last_company_id, batch_size):
    table = dynamodb.Table(table_name)
    scan_kwargs = {"Limit": batch_size}

    # Starte den Scan ab dem letzten verarbeiteten company_id
    if last_company_id:
        scan_kwargs["ExclusiveStartKey"] = {"company_id": last_company_id}

    response = table.scan(**scan_kwargs)
    return response["Items"], response.get("LastEvaluatedKey", None)


# Musik mit der Suno API generieren
def generate_music(prompt, tags, title, make_instrumental=False, wait_audio=False):
    # API-Endpunkt
    url = "https://suno-api-mu-sable.vercel.app/api/custom_generate"

    # Anfrageparameter
    payload = {
        "prompt": prompt,
        "tags": tags,
        "title": title,
        "make_instrumental": make_instrumental,
        "wait_audio": wait_audio,
    }

    # Header für die Anfrage
    headers = {"Content-Type": "application/json"}

    try:
        # Sende POST-Anfrage an die API
        response = requests.post(url, json=payload, headers=headers)

        # Überprüfe die Antwort
        if response.status_code == 200:
            # Erfolgreiche Anfrage
            result = response.json()

            # Extrahiere die IDs der generierten Songs
            song_ids = [clip["id"] for clip in result]

            # Gebe die IDs aus
            print("Generierte Song-IDs:")
            print(song_ids)

            return song_ids
        else:
            # Fehler bei der Anfrage
            print(f"Fehler bei der Anfrage: {response.status_code}")
            print(response.text)
            return []

    except Exception as e:
        print(f"Es ist ein Fehler aufgetreten: {e}")
        return []


# Hauptprozess
def main():
    last_company_id = load_progress()
    batch_size = 100  # Anzahl der Einträge pro Batch

    # ThreadPoolExecutor nur einmal initialisieren und über den gesamten Prozess verwenden
    with ThreadPoolExecutor(max_workers=num_workers) as executor:
        while True:
            companies, last_evaluated_key = fetch_companies_from_dynamodb(
                last_company_id, batch_size
            )

            if not companies:
                print("Alle Unternehmen sind verarbeitet.")
                break

            # Worker werden fortlaufend mit Aufgaben versorgt
            future_to_company = {
                executor.submit(generate_and_store_music, company): company
                for company in companies
            }

            # Warte auf den Abschluss aller Aufgaben des aktuellen Batches
            for future in as_completed(future_to_company):
                company = future_to_company[future]
                try:
                    future.result()  # Wenn eine Exception auftritt, wird sie hier ausgelöst
                except Exception as e:
                    print(
                        f"Fehler bei der Verarbeitung von {company['company_id']}: {e}"
                    )

            # Aktualisiere das letzte company_id für den Fortschritt
            if last_evaluated_key:
                last_company_id = last_evaluated_key["company_id"]
            else:
                break


if __name__ == "__main__":
    main()

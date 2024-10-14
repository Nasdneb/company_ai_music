import boto3
import requests
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from . import excerpt_generator
from urllib.parse import quote
from random import randint
import time

# DynamoDB und S3 initialisieren
dynamodb = boto3.resource("dynamodb")
s3 = boto3.client("s3")

# Globale Variablen
table_name = "company_info"
progress_file = "songs_progress.json"
num_workers = 10
debug_mode = True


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


# Song lokal speichern
def save_song_locally(song_content, filename="song.mp3"):
    local_directory = "temp_songs"
    if not os.path.exists(local_directory):
        os.makedirs(local_directory)
    song_path = os.path.join(local_directory, filename)
    with open(song_path, "wb") as f:
        f.write(song_content)
    return song_path


def get_song_info(song_ids):
    # Basis-URL für den GET-Request
    base_url = "http://localhost:3000/api/get"

    # Die Song-IDs als durch "," getrennten String formatieren
    ids_string = ",".join(song_ids)

    # Die Song-IDs URL-kodieren
    url_ids = quote(ids_string)

    # URL mit Query-String für die IDs zusammenbauen
    full_url = f"{base_url}?ids={url_ids}"

    headers = {
        "Content-Type": "application/json",
        "accept": "application/json",
    }

    try:
        # HTTP GET-Anfrage senden
        response = requests.get(full_url, headers=headers)

        if response.status_code == 200:
            return response.json()
        else:
            print(f"Fehler bei der Anfrage: {response.status_code}")
            print(response.text)
            return None
    except Exception as e:
        print(f"Es ist ein Fehler aufgetreten: {e}")
        return None


def get_song_url_with_retry(song_ids, max_attempts=6):
    attempt = 0
    song_urls = None

    while attempt < max_attempts:
        song_infos = get_song_info(song_ids)

        if song_infos[0]["audio_url"]:
            return song_infos[0]["audio_url"]

        # Warte 3 sekunden
        print(f"Versuch {attempt + 1} fehlgeschlagen, warte 3 Sekunden...")
        time.sleep(3)

        attempt += 1

    return None


def download_excerpt(song_url, output_path, estimated_bitrate_kbps=128):
    try:
        # Starte den Stream-Download
        response = requests.get(song_url, stream=True, allow_redirects=True)

        if response.status_code == 200:
            # Berechne die Datenmenge, die für 15 Sekunden benötigt wird (in KB)
            bytes_to_download = (estimated_bitrate_kbps * 15 * 1024) // 8

            print(f"Erwartete Downloadgröße für 15 Sekunden: {bytes_to_download} Bytes")

            downloaded_bytes = 0
            with open(output_path, "wb") as f:
                # Lade den Inhalt in Chunks herunter
                for chunk in response.iter_content(chunk_size=1024):  # 1 KB pro Chunk
                    if chunk:  # Wenn Chunk vorhanden ist
                        f.write(chunk)
                        downloaded_bytes += len(chunk)

                        # Wenn wir genug Bytes für die ersten 15 Sekunden heruntergeladen haben, stoppen
                        if downloaded_bytes >= bytes_to_download:
                            print(
                                f"Download der ersten 15 Sekunden abgeschlossen. Bytes heruntergeladen: {downloaded_bytes}"
                            )
                            break
        else:
            print(
                f"Fehler beim Herunterladen der Datei. Status Code: {response.status_code}"
            )
            print(response.text)  # Fehlertext ausgeben
    except Exception as e:
        print(f"Es ist ein Fehler aufgetreten: {e}")


# Musik generieren und in DynamoDB speichern
def generate_and_store_music(entry):
    try:
        prompt = f"Firmenmusik für Firma {entry['company_title']} aus der Branche {entry['industry']} im Stil von Pop-Rock auf deutsch"
        # Musikproduktion über Suno API
        song_ids = generate_music(prompt)
        if song_ids:
            excerpt_url = None
            song_url = get_song_url_with_retry(song_ids)
            excerpt_key = f"{song_ids[0]}_excerpt"

            if song_url:
                excerpt_path = "excerpt.mp3"
                download_excerpt(song_url, excerpt_path)

                with open(excerpt_path, "rb") as excerpt_file:
                    s3.put_object(
                        Bucket="song-excerpts", Key=excerpt_key, Body=excerpt_file
                    )
                os.remove(excerpt_path)
            else:
                print(f"No Song URL found")

            song_url1 = f"https://cdn1.suno.ai/{song_ids[0]}.mp3"
            song_url2 = f"https://cdn1.suno.ai/{song_ids[1]}.mp3"
            excerpt_url = f"{s3.meta.endpoint_url}/song-excerpts/{excerpt_key}"
            update_dynamodb(entry["company_id"], song_url1, song_url2, excerpt_url)
            save_progress(entry["company_id"])
        else:
            print("Keine Song-IDs vorhanden.")
    except Exception as e:
        print(f"Fehler bei der Verarbeitung von {entry['company_id']}: {e}")


# DynamoDB-Update
def update_dynamodb(company_id, song1_key, song2_key, song_excerpt_url):
    table = dynamodb.Table(table_name)
    table.update_item(
        Key={"company_id": company_id},
        UpdateExpression="SET song1_url = :key1, song2_url = :key2, song_excerpt_url = :excerpt",
        ExpressionAttributeValues={
            ":key1": song1_key,
            ":key2": song2_key,
            ":excerpt": song_excerpt_url,
        },
    )


# DynamoDB Batch-Lesen
def fetch_companies_from_dynamodb(last_company_id, batch_size):
    table = dynamodb.Table(table_name)
    scan_kwargs = {"Limit": batch_size}
    if last_company_id:
        scan_kwargs["ExclusiveStartKey"] = {"company_id": last_company_id}
    response = table.scan(**scan_kwargs)
    return response["Items"], response.get("LastEvaluatedKey", None)


# Musik mit der Suno API generieren
def generate_songtext(prompt):
    url = "https://suno-api-mu-sable.vercel.app/api/generate_lyrics"
    payload = {"prompt": prompt}
    headers = {
        "Content-Type": "application/json",
        "accept": "application/json",  # Optionaler Header wie in deinem cURL-Beispiel
    }
    try:
        response = requests.post(url, json=payload, headers=headers)
        if response.status_code == 200:
            return response.json()
        else:
            print(f"Fehler bei der Anfrage: {response.status_code}")
            print(response.text)
            return []
    except Exception as e:
        print(f"Es ist ein Fehler aufgetreten: {e}")
        return []


# Musik mit der Suno API generieren
def generate_music(prompt):
    url = "http://localhost:3000/api/generate"
    payload = {
        "prompt": prompt,
        "make_instrumental": False,
        "model": "chirp-v3-5|chirp-v3-0",
        "wait_audio": False,
    }
    headers = {
        "Content-Type": "application/json",
        "accept": "application/json",  # Optionaler Header wie in deinem cURL-Beispiel
    }
    try:
        response = requests.post(url, json=payload, headers=headers)
        if response.status_code == 200:
            result = response.json()
            song_ids = [clip["id"] for clip in result]
            print("Generierte Song-IDs:", song_ids)
            return song_ids
        else:
            print(f"Fehler bei der Anfrage: {response.status_code}")
            print(response.text)
            return []
    except Exception as e:
        print(f"Es ist ein Fehler aufgetreten: {e}")
        return []


# Hauptprozess
def main():
    last_company_id = load_progress()
    batch_size = (
        2 if debug_mode else 100
    )  # Begrenze die Anzahl der Einträge im Debug-Modus

    if debug_mode:
        print("DEBUG-MODUS: Verarbeite sequentiell 2 Einträge")
        companies, _ = fetch_companies_from_dynamodb(last_company_id, batch_size)
        for company in companies:
            # Zeit vor der Verarbeitung erfassen
            start_time = time.time()
            # Musik generieren und speichern
            generate_and_store_music(company)
            # Zeit nach der Verarbeitung erfassen
            end_time = time.time()
            # Dauer der Verarbeitung berechnen
            processing_time = end_time - start_time
            # Ausgabe der verarbeiteten Zeit
            print(
                f"Verarbeitung für Company {company['company_title']} dauerte: {processing_time:.2f} Sekunden"
            )
    else:
        with ThreadPoolExecutor(max_workers=num_workers) as executor:
            while True:
                companies, last_evaluated_key = fetch_companies_from_dynamodb(
                    last_company_id, batch_size
                )
                if not companies:
                    print("Alle Unternehmen sind verarbeitet.")
                    break
                future_to_company = {
                    executor.submit(generate_and_store_music, company): company
                    for company in companies
                }
                for future in as_completed(future_to_company):
                    company = future_to_company[future]
                    try:
                        future.result()
                    except Exception as e:
                        print(
                            f"Fehler bei der Verarbeitung von {company['company_id']}: {e}"
                        )
                if last_evaluated_key:
                    last_company_id = last_evaluated_key["company_id"]
                else:
                    break


if __name__ == "__main__":
    main()

import boto3
import requests
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading
from . import excerpt_generator
from urllib.parse import quote
from random import randint
import time
import uuid
import logging

# Logging mit PID initialisieren
logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s - %(levelname)s - %(process)d - %(message)s",
)

logging.getLogger("boto3").setLevel(logging.WARNING)
logging.getLogger("requests").setLevel(logging.WARNING)
logging.getLogger("urllib3").setLevel(logging.WARNING)
logging.getLogger("botocore").setLevel(logging.WARNING)

# DynamoDB und S3 initialisieren
dynamodb = boto3.resource("dynamodb")
s3 = boto3.client("s3")

# Globale Variablen
table_name = "company_info"
progress_file = "songs_progress.json"
num_workers = 10
debug_mode = True
seq = True
# Semaphore, das maximal 3 gleichzeitige Anfragen zulässt
semaphore = threading.Semaphore(3)

piapi_key = "8d375925086b0b6b1d47adf66724077612932a2f11fc52b7e0dc5c3796bfcff4"

# vercel
vercel = "https://suno-api-sage-phi.vercel.app"
# local
localhost = "http://localhost:3000"

host = localhost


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


def get_song_info_piapi(task_id):
    # Basis-URL für den GET-Request
    url = f"https://api.piapi.ai/api/v1/task/{task_id}"
    headers = {"x-api-key": piapi_key}
    try:
        response = requests.get(url, headers=headers)
        return response.json()
    except Exception as e:
        print(f"Es ist ein Fehler aufgetreten: {e}")
        return None


def get_song_ids_with_retry_piapi(task_id, max_attempts=5):
    attempt = 0
    song_urls = None

    while attempt < max_attempts:
        # Basis-URL für den GET-Request
        song_infos = get_song_info_piapi(task_id)

        if song_infos:
            return list(song_infos["data"]["output"]["clips"].keys())

        # Warte 3 sekunden
        logging.info(
            f"<get_song_ids> Versuch {attempt + 1} fehlgeschlagen, warte 2 Sekunden..."
        )
        time.sleep(2)

        attempt += 1


def get_song_info(song_ids):
    # Basis-URL für den GET-Request
    base_url = f"{host}/api/get"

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
        with semaphore:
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


def get_song_url_with_retry_piapi(task_id, max_attempts=8):
    attempt = 0
    song_urls = None

    while attempt < max_attempts:
        song_infos = get_song_info_piapi(task_id)

        # Überprüfe, ob "clips" vorhanden ist
        clips = song_infos["data"]["output"].get("clips", {})

        if clips:
            # Den ersten Clip über den Index extrahieren
            first_clip = list(clips.values())[
                0
            ]  # Nimm das erste Element aus der Clips-Liste
            audio_url = first_clip.get("audio_url")

            if audio_url:
                return audio_url

        # Warte 3 sekunden
        logging.info(
            f"<get_audio_url> Versuch {attempt + 1} fehlgeschlagen, warte 3 Sekunden..."
        )
        time.sleep(3)

        attempt += 1

    return None


def get_songtext_with_retry_piapi(task_id, max_attempts=8):
    attempt = 0
    songtext = None
    song_title = None

    while attempt < max_attempts:
        song_infos = get_song_info_piapi(task_id)

        songtext = song_infos["data"]["output"]["text"]
        song_title = song_infos["data"]["output"]["title"]

        if songtext and song_title:
            return songtext, song_title

        # Warte 3 sekunden
        logging.info(
            f"<get_audio_url> Versuch {attempt + 1} fehlgeschlagen, warte 3 Sekunden..."
        )
        time.sleep(3)

        attempt += 1

    return None


def get_song_url_with_retry(song_ids, max_attempts=8):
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


def check_song_completed(song_ids, start_time):
    attempt = 0
    song_urls = None

    while True:
        song_infos = get_song_info(song_ids)
        middle_time = time.time() - start_time
        print(f"time passed: {middle_time:.2f}s")
        print(f"song status: {song_infos[0]["status"]}")
        if song_infos[0]["status"] == "complete":
            return

        # Warte 3 sekunden
        print(f"Versuch {attempt + 1} fehlgeschlagen, warte 3 Sekunden...")
        time.sleep(3)

        attempt += 1

    return None


def download_excerpt(song_url, output_path, estimated_bitrate_kbps=128):
    try:
        # Verzeichnis erstellen, falls es nicht existiert
        directory = os.path.dirname(output_path)
        if not os.path.exists(directory):
            os.makedirs(directory)
            print(f"Verzeichnis '{directory}' erstellt.")

        # Starte den Stream-Download
        response = requests.get(song_url, stream=True, allow_redirects=True)

        if response.status_code == 200:
            # Berechne die Datenmenge, die für 20 Sekunden benötigt wird (in KB)
            bytes_to_download = (estimated_bitrate_kbps * 20 * 1024) // 8

            print(f"Erwartete Downloadgröße für 20 Sekunden: {bytes_to_download} Bytes")

            downloaded_bytes = 0
            with open(output_path, "wb") as f:
                # Lade den Inhalt in Chunks herunter
                for chunk in response.iter_content(chunk_size=1024):  # 1 KB pro Chunk
                    if chunk:  # Wenn Chunk vorhanden ist
                        f.write(chunk)
                        downloaded_bytes += len(chunk)

                        # Wenn wir genug Bytes für die ersten 20 Sekunden heruntergeladen haben, stoppen
                        if downloaded_bytes >= bytes_to_download:
                            print(
                                f"Download der ersten 20 Sekunden abgeschlossen. Bytes heruntergeladen: {downloaded_bytes}"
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
    logging.info(f"starting generation for {entry["company_title"]}")
    start_time = time.time()
    try:
        # Worker-ID für den Dateinamen generieren
        worker_id = threading.current_thread().name

        style = "Charts, Pop-Rock, Eingängig, Optimistisch"
        negative_style = "hard rock, metal"
        prompt = f"""
        Firmenmusik für {entry["company_title"]} 
        aus Branche {entry["industry"]}
        auf deutsch.
        Firmenname am Ende des 1. Vers nennen. 
        Stil ist {style}
        """
        # Songtext generieren
        songtext_task_id = generate_songtext_piapi(prompt)
        if songtext_task_id:
            logging.info("waiting 5 seconds for lyrics...")
            time.sleep(5)
            songtext, song_title = get_songtext_with_retry_piapi(songtext_task_id)

        if not songtext and song_title:
            logging.error(f"error retrieving songtext for task ID {songtext_task_id}")
            return

        # Musikproduktion über Suno API
        task_id = generate_music_piapi(songtext, song_title, style, negative_style)

        if task_id:
            # 30 sekunden auf streaming bereitschaft warten
            logging.info("waiting 25 seconds for song generation...")
            time.sleep(25)
            excerpt_url = None
            song_ids = get_song_ids_with_retry_piapi(task_id)
            if not song_ids:
                logging.error(f"error retrieving song IDs for task ID {task_id}")
                return
            song_url = get_song_url_with_retry_piapi(task_id)
            excerpt_key = f"{song_ids[0]}_excerpt.mp3"

            if song_url:
                # Generiere einen eindeutigen Dateinamen für jeden Worker
                unique_filename = f"{worker_id}_{uuid.uuid4().hex[:8]}_excerpt.mp3"
                excerpt_path = f"/tmp/{unique_filename}"

                # Lade den Song-Excerpt herunter
                download_excerpt(song_url, excerpt_path)

                # Speichere den Excerpt in S3
                with open(excerpt_path, "rb") as excerpt_file:
                    s3.put_object(
                        Bucket="song-excerpts", Key=excerpt_key, Body=excerpt_file
                    )
                # Erstelle die URL des Excerpts in S3
                excerpt_url = f"{s3.meta.endpoint_url}/song-excerpts/{excerpt_key}"
                # Entferne die temporäre Datei nach dem Hochladen
                os.remove(excerpt_path)
            else:
                logging.warning(f"No Song URL found for task_id {task_id}")

            # Aktualisiere DynamoDB mit der Excerpt-URL
            update_dynamodb(entry["company_id"], song_ids[0], song_ids[1], excerpt_url)

            processing_time = time.time() - start_time
            logging.info(
                f"db and progress saved for {entry['company_title']}: {processing_time:.2f}"
            )
        else:
            logging.error("Keine Task ID erhalten")
            return time.time() - start_time

    except Exception as e:
        logging.error(f"Fehler bei der Verarbeitung von {entry['company_id']}: {e}")
        return time.time() - start_time


# DynamoDB-Update
def update_dynamodb(company_id, song1_key, song2_key, song_excerpt_url):
    # Aktuellen Unix-Timestamp erhalten (Sekunden seit 1. Januar 1970)
    current_timestamp = int(time.time())

    # Update in DynamoDB durchführen
    table = dynamodb.Table(table_name)
    table.update_item(
        Key={"company_id": company_id},
        UpdateExpression="SET song1_id = :key1, song2_id = :key2, song_excerpt_url = :excerpt, song_produced = :produced",
        ExpressionAttributeValues={
            ":key1": song1_key,
            ":key2": song2_key,
            ":excerpt": song_excerpt_url,
            ":produced": current_timestamp,  # Aktueller Timestamp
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
    url = f"{host}/api/generate_lyrics"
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
    url = f"{host}/api/generate"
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


# Musik mit der Topmediai API generieren
def generate_music_topmedia(prompt):
    apikey = "712a818bb41041fea2e7d1b767fb7bc7"
    url = "https://api.topmediai.com/v1/music"
    payload = {
        "is_auto": 1,
        "prompt": prompt,
        "lyrics": "",
        "title": "",
        "instrumental": 0,
    }
    headers = {
        "x-api-key": "712a818bb41041fea2e7d1b767fb7bc7",
        "Content-Type": "application/json",
        "accept": "application/json",  # Optionaler Header wie in deinem cURL-Beispiel
    }
    try:
        response = requests.post(url, json=payload, headers=headers)
        if response.status_code == 200:
            result = response.json()
            item_uuids = [item["item_uuid"] for item in result["data"]]
            print("Generierte Song-IDs:", item_uuids)
            return item_uuids
        else:
            print(f"Fehler bei der Anfrage: {response.status_code}")
            print(response.text)
            return []
    except Exception as e:
        print(f"Es ist ein Fehler aufgetreten: {e}")
        return []


def generate_music_piapi(songtext, title, style, negative_style):
    start_time = time.time()
    endpoint = "https://api.piapi.ai/api/v1/task"
    headers = {"X-API-KEY": piapi_key}
    data = {
        "model": "suno",
        "task_type": "generate_music_custom",
        "input": {
            "prompt": songtext,
            "title": title,
            "tags": style,
            "negative_tags": negative_style,
            "model_version": "chirp-v3-5",
        },
        "config": {
            "service_mode": "public",
            "webhook_config": {"endpoint": "", "secret": ""},
        },
    }

    try:
        response = requests.post(endpoint, headers=headers, json=data)
        response_data = response.json()

        # Task ID extrahieren
        return response_data["data"]["task_id"]
    except Exception as e:
        logging.error(f"<generate_music_piapi> Es ist ein Fehler aufgetreten: {e}")
        return []


def generate_songtext_piapi(prompt):
    start_time = time.time()
    endpoint = "https://api.piapi.ai/api/v1/task"
    headers = {"X-API-KEY": piapi_key}
    data = {
        "model": "suno",
        "task_type": "generate_lyrics",
        "input": {
            "prompt": prompt,
            "model_version": "chirp-v3-5",
        },
        "config": {
            "service_mode": "public",
            "webhook_config": {"endpoint": "", "secret": ""},
        },
    }

    try:
        response = requests.post(endpoint, headers=headers, json=data)
        response_data = response.json()

        return response_data["data"]["task_id"]
    except Exception as e:
        logging.error(f"<generate_music_piapi> Es ist ein Fehler aufgetreten: {e}")
        return []


def test_song_time():
    start_time = time.time()
    song_ids = generate_music_topmedia("a really heavy heavy heavy metal song!!!")

    end_time = time.time() - start_time
    print(f"it took {end_time:.2f} seconds")


def test_stream():
    start_time = time.time()
    excerpt_path = "/tmp/excepert.mp3"
    download_excerpt(
        "https://s3.eu-north-1.amazonaws.com/song-excerpts/612fb66e-b9bf-4423-a874-7860573d04cc_excerpt",
        excerpt_path,
    )
    os.remove(excerpt_path)
    end_time = time.time() - start_time
    print(f"it took {end_time:.2f} seconds")


# Hauptprozess
def main():
    last_company_id = load_progress()
    batch_size = num_workers  # Begrenze die Anzahl der Einträge im Debug-Modus

    if seq:
        print(f"SEQUENTIELLE Verarbeitung von {batch_size} Einträgen")
        companies, last_evaluated_key = fetch_companies_from_dynamodb(
            last_company_id, batch_size
        )

        # Sequentielle Verarbeitung
        for company in companies:
            try:
                generate_and_store_music(company)
                save_progress(company["company_id"])
            except Exception as e:
                logging.error(
                    f"Fehler bei der Verarbeitung von {company['company_id']}: {e}"
                )
        return

    elif debug_mode:
        logging.info(
            f"DEBUG-MODUS: Verarbeite parallel {batch_size} Einträge mit {num_workers} Threads"
        )
        companies, last_evaluated_key = fetch_companies_from_dynamodb(
            last_company_id, batch_size
        )

        # Parallelisierte Verarbeitung mit ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=num_workers) as executor:
            future_to_company = {
                executor.submit(generate_and_store_music, company): company
                for company in companies
            }

        # Warten auf den Abschluss der Worker
        for future in as_completed(future_to_company):
            company = future_to_company[future]
            try:
                future.result()  # Ergebnis der Verarbeitung abwarten
            except Exception as e:
                logging.error(
                    f"Fehler bei der Verarbeitung von {company['company_id']}: {e}"
                )

        # Fortschritt speichern
        save_progress(last_evaluated_key["company_id"] if last_evaluated_key else None)

    else:
        with ThreadPoolExecutor(max_workers=num_workers) as executor:
            while True:
                companies, last_evaluated_key = fetch_companies_from_dynamodb(
                    last_company_id, batch_size
                )
                if not companies:
                    logging.info("Alle Unternehmen sind verarbeitet.")
                    break

                # Parallele Verarbeitung der Jobs
                future_to_company = {
                    executor.submit(generate_and_store_music, company): company
                    for company in companies
                }

                # Überwachung der Worker
                for future in as_completed(future_to_company):
                    company = future_to_company[future]
                    try:
                        future.result()
                    except Exception as e:
                        logging.error(
                            f"Fehler bei der Verarbeitung von {company['company_id']}: {e}"
                        )

                # Fortschritt speichern
                save_progress(
                    last_evaluated_key["company_id"] if last_evaluated_key else None
                )

                if last_evaluated_key:
                    last_company_id = last_evaluated_key["company_id"]
                else:
                    break


if __name__ == "__main__":
    main()

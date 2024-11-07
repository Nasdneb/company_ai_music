import boto3
import requests
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading
import multiprocessing
from urllib.parse import quote
import time
import uuid
import logging
from concurrent.futures import ProcessPoolExecutor, as_completed
from tqdm import tqdm
from dotenv import load_dotenv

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

# .env-Datei laden
load_dotenv(".env.music_production")

# Werte aus .env laden und Variablen zuweisen
songtext_semaphore = threading.Semaphore(int(os.getenv("SONGTEXT_SEMAPHORE", 1)))
songtext_waittime = int(os.getenv("SONGTEXT_WAITTIME", 2))
table_name = os.getenv("TABLE_NAME", "company_info")
progress_file = os.getenv("PROGRESS_FILE", "songs_progress.json")
num_workers = int(os.getenv("NUM_WORKERS", 10))
num_batches = int(os.getenv("NUM_BATCHES", 2))
debug_mode = os.getenv("DEBUG_MODE", "True").lower() in ("true", "1")
seq = os.getenv("SEQ", "False").lower() in ("true", "1")
piapi_key = os.getenv("PIAPI_KEY", "")
max_entries = int(os.getenv("MAX_ENTRIES", 80000))  # Maximal zu verarbeitende Einträge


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


def get_song_ids_with_retry_piapi(task_id, max_attempts=10):
    attempt = 0

    while attempt < max_attempts:
        # Basis-URL für den GET-Request
        song_infos = get_song_info_piapi(task_id)

        # Überprüfen, ob `song_infos` nicht `None` ist
        if song_infos is None:
            logging.warning(
                f"Attempt {attempt} failed: `get_song_info_piapi` returned None"
            )
            attempt += 1
            time.sleep(2)
            continue

        # Prüfen, ob der Status "failed" ist
        status = song_infos.get("data", {}).get("status")
        if status == "failed":
            logging.error(
                f"Song generation failed with status 'failed'. Response: {song_infos}"
            )
            return None, "failed"  # Bei Fehlschlag "failed" zurückgeben

        # Sicheren Zugriff auf `clips` sicherstellen
        clips = song_infos.get("data", {}).get("output", {}).get("clips")

        # Prüfen, ob `clips` ein Dictionary ist und keine None
        if isinstance(clips, dict):
            keys = list(clips.keys())
            if keys:
                # logging.info(f"Got song IDs: {keys}")
                return keys, "success"
        else:
            logging.warning(
                f"`clips` is None or not a dictionary in attempt {attempt}. Response: {song_infos}"
            )

        logging.info(f"Attempt {attempt} to get song IDs failed, retrying...")
        time.sleep(2)
        attempt += 1

    logging.error("Failed to retrieve song IDs after maximum attempts.")
    return None, "max_attempts_exceeded"


def get_song_url_with_retry_piapi(task_id, max_attempts=10):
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
                # logging.info(f"got audio url after {attempt * 3} seconds")
                return audio_url

        # Warte 3 sekunden
        time.sleep(3)

        attempt += 1

    return None


def get_songtext_with_retry_piapi(task_id, max_attempts=10):
    attempt = 0
    songtext = None
    song_title = None

    while attempt < max_attempts:
        song_infos = get_song_info_piapi(task_id)
        status = song_infos.get("data", {}).get("status", "Unknown status")
        if status == "failed":
            logging.info(f"lyrics generation failed")
            return None, None

        songtext = song_infos["data"]["output"]["text"]
        song_title = song_infos["data"]["output"]["title"]

        if songtext and song_title:
            # logging.info(f"got songtext after {attempt * 3} seconds")
            return songtext, song_title
        # Warte 3 sekunden
        time.sleep(3)

        attempt += 1

    return None, None


def download_excerpt(song_url, output_path, estimated_bitrate_kbps=128):
    try:
        start_time = time.time()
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

            downloaded_bytes = 0
            with open(output_path, "wb") as f:
                # Lade den Inhalt in Chunks herunter
                for chunk in response.iter_content(chunk_size=1024):  # 1 KB pro Chunk
                    if chunk:  # Wenn Chunk vorhanden ist
                        f.write(chunk)
                        downloaded_bytes += len(chunk)

                        # Wenn wir genug Bytes für die ersten 20 Sekunden heruntergeladen haben, stoppen
                        if downloaded_bytes >= bytes_to_download:
                            # logging.info( f"Download took {(time.time() - start_time):.2f} seconds")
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
    logging.info(f"starting generation for {entry['company_title']}")
    start_time = time.time()
    company_description = entry.get("company_description", "")
    try:
        # Worker-ID für den Dateinamen generieren
        worker_id = threading.current_thread().name

        style = "Charts, Pop-Rock, Eingängig, Optimistisch"
        negative_style = "hard rock, metal"
        prompt = f"""
        Firmenmusik für "{entry["company_title"]}" 
        aus Branche "{entry["industry"]}"
        auf deutsch.
        Firmenname am Anfang des 1. Vers nennen. 
        Stil ist {style}.

        {company_description}
        """
        # Songtext generieren
        max_prompt_length = 1000
        prompt = (
            prompt[:max_prompt_length] if len(prompt) > max_prompt_length else prompt
        )

        max_attempts = 5
        attempt = 0
        songtext, song_title = None, None

        while (songtext is None or song_title is None) and attempt < max_attempts:
            attempt += 1
            # logging.info(
            #     f"Attempt {attempt}/{max_attempts} to generate and retrieve song lyrics..."
            # )

            # Generiere Songtext-Task-ID
            songtext_task_id = generate_songtext_piapi(prompt)
            if songtext_task_id:
                logging.info("generating lyrics...")
                time.sleep(3)

                # Versuche, den Songtext und den Titel abzurufen
                songtext, song_title = get_songtext_with_retry_piapi(songtext_task_id)

                # Überprüfen, ob das Abrufen erfolgreich war
                if not (songtext and song_title):
                    logging.warning(
                        f"Attempt: {attempt} Failed to retrieve lyrics and title, retrying the entire process..."
                    )
            else:
                logging.error("Failed to generate songtext task ID.")
                break

        if not songtext and song_title:
            logging.error(f"error retrieving songtext for task ID {songtext_task_id}")
            return

        songtext = "[Very Short Intro]\n" + songtext

        # Musikproduktion über Suno API
        max_retries = 5
        attempt = 0
        song_ids, status = None, None
        task_id = None

        while attempt < max_retries:
            attempt += 1

            # Musikgenerierung mit API starten
            task_id = generate_music_piapi(songtext, song_title, style, negative_style)

            if task_id:
                # Warte 30 Sekunden, bis das Streaming verfügbar ist
                logging.info(f"Generating song attempt {attempt}...")
                time.sleep(25)

                # Abrufen der Song-IDs
                song_ids, status = get_song_ids_with_retry_piapi(task_id)

                # Überprüfen, ob die Song-IDs erfolgreich abgerufen wurden
                if status == "success":
                    break  # Schleife beenden, da der Abruf erfolgreich war
                elif status == "failed":
                    logging.warning(
                        "Song generation failed, retrying entire process..."
                    )
                elif status == "max_attempts_exceeded":
                    logging.warning(
                        "Maximum attempts to retrieve song IDs exceeded. retrying"
                    )
            else:
                logging.error("Failed to generate music task ID, retrying...")

        if status != "success":
            logging.error(
                "Failed to generate and retrieve song after multiple attempts."
            )
        if not song_ids:
            if task_id:
                logging.error(f"error retrieving song IDs for task ID {task_id}")
                # save the task ID at least (and get the songs later maybe)
                update_dynamodb(
                    entry["company_id"],
                    "missing",
                    "missing",
                    "missing",
                    task_id,
                )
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
            excerpt_url = "missing"
            logging.warning(f"No Song URL found for task_id {task_id}")

        # Aktualisiere DynamoDB mit der Excerpt-URL
        update_dynamodb(
            entry["company_id"],
            song_ids[0],
            song_ids[1],
            excerpt_url,
            task_id,
        )

        processing_time = time.time() - start_time
        logging.info(
            f"<FINISHED>: song generation completed: {entry['company_title']}: {processing_time:.2f}"
        )

    except Exception as e:
        logging.error(f"Fehler bei der Verarbeitung von {entry['company_id']}: {e}")
        return time.time() - start_time


# DynamoDB-Update
def update_dynamodb(company_id, song1_key, song2_key, song_excerpt_url, task_id):
    # Aktuellen Unix-Timestamp erhalten (Sekunden seit 1. Januar 1970)
    current_timestamp = int(time.time())

    # Update in DynamoDB durchführen
    table = dynamodb.Table(table_name)
    table.update_item(
        Key={"company_id": company_id},
        UpdateExpression="SET song1_id = :key1, song2_id = :key2, song_excerpt_url = :excerpt, song_produced = :produced, piapi_task_id = :task_id",
        ExpressionAttributeValues={
            ":key1": song1_key,
            ":key2": song2_key,
            ":excerpt": song_excerpt_url,
            ":produced": current_timestamp,  # Aktueller Timestamp
            ":task_id": task_id,  # Aktueller Timestamp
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

    with songtext_semaphore:
        try:
            response = requests.post(endpoint, headers=headers, json=data)
            response_data = response.json()
            time.sleep(songtext_waittime)
            return response_data["data"]["task_id"]
        except Exception as e:
            logging.error(
                f"<generate_songtext_piapi> Es ist ein Fehler aufgetreten: {e}"
            )
            return []


# Hauptprozess
def main():
    last_company_id = load_progress()
    batch_size = num_workers  # Begrenze die Anzahl der Einträge im Debug-Modus
    processed_entries = 0  # Zähler für die verarbeiteten Einträge

    if seq:
        print(f"SEQUENTIELLE Verarbeitung von {batch_size} Einträgen")
        companies, last_evaluated_key = fetch_companies_from_dynamodb(
            last_company_id, batch_size
        )

        # Sequentielle Verarbeitung mit Begrenzung
        for company in companies:
            if processed_entries >= max_entries:
                print("Maximale Anzahl von 80.000 Einträgen erreicht.")
                return
            try:
                generate_and_store_music(company)
                save_progress(company["company_id"])
                processed_entries += 1
            except Exception as e:
                logging.error(
                    f"Fehler bei der Verarbeitung von {company['company_id']}: {e}"
                )
        return

    elif debug_mode:
        debug_max_entries = batch_size * num_batches
        print(f"DEBUG: Parallele Verarbeitung von {batch_size} Einträgen")
        with ThreadPoolExecutor(max_workers=num_workers) as executor, tqdm(
            total=debug_max_entries, desc="Processing Companies"
        ) as pbar:
            while processed_entries < debug_max_entries:
                companies, last_evaluated_key = fetch_companies_from_dynamodb(
                    last_company_id, batch_size
                )
                if not companies:
                    logging.info("Alle Unternehmen sind verarbeitet.")
                    break

                # Parallele Verarbeitung der Jobs mit Fortschrittsanzeige
                future_to_company = {
                    executor.submit(generate_and_store_music, company): company
                    for company in companies
                }

                # Überwachung der Worker und Aktualisierung der Fortschrittsanzeige
                for future in as_completed(future_to_company):
                    company = future_to_company[future]
                    try:
                        future.result()
                        processed_entries += 1
                        pbar.update(1)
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

                # Prüfe, ob das Limit erreicht ist
                if processed_entries >= debug_max_entries:
                    logging.info(
                        f"Maximale Anzahl von {debug_max_entries} Einträgen erreicht."
                    )
                    break

    else:
        print(f"Parallele Verarbeitung von {max_entries} Einträgen")
        with ThreadPoolExecutor(max_workers=num_workers) as executor, tqdm(
            total=max_entries, desc="Processing Companies"
        ) as pbar:
            while processed_entries < max_entries:
                companies, last_evaluated_key = fetch_companies_from_dynamodb(
                    last_company_id, batch_size
                )
                if not companies:
                    logging.info("Alle Unternehmen sind verarbeitet.")
                    break

                # Parallele Verarbeitung der Jobs mit Fortschrittsanzeige
                future_to_company = {
                    executor.submit(generate_and_store_music, company): company
                    for company in companies
                }

                # Überwachung der Worker und Aktualisierung der Fortschrittsanzeige
                for future in as_completed(future_to_company):
                    company = future_to_company[future]
                    try:
                        future.result()
                        processed_entries += 1
                        pbar.update(1)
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

                # Prüfe, ob das Limit erreicht ist
                if processed_entries >= max_entries:
                    logging.info(
                        f"Maximale Anzahl von {max_entries} Einträgen erreicht."
                    )
                    break


if __name__ == "__main__":
    main()

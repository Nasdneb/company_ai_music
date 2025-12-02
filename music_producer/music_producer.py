import signal
import traceback
import boto3
import requests
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed, wait, FIRST_COMPLETED
import threading
import multiprocessing
from urllib.parse import quote
import time
import uuid
import logging
from concurrent.futures import ProcessPoolExecutor, as_completed
from tqdm import tqdm
from dotenv import load_dotenv
from queue import Queue
from firm_data_scraper.helper import db_helper, google_vertex, claude
from multiprocessing import Semaphore, current_process, Lock
from botocore.config import Config

# Logging mit PID initialisieren
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(process)d - %(message)s",
)

logging.getLogger("boto3").setLevel(logging.WARNING)
logging.getLogger("requests").setLevel(logging.WARNING)
logging.getLogger("urllib3").setLevel(logging.WARNING)
logging.getLogger("botocore").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)

# DynamoDB und S3 initialisieren
config = Config(
    region_name="eu-north-1",
    max_pool_connections=50,  # Erhöhe den Verbindungspool auf 50
)

dynamodb = boto3.resource("dynamodb", config=config)
s3 = boto3.client("s3")

# .env-Datei laden
load_dotenv("./.env.music_production")

progress = {
    "last_company_id": "1b866034a51aea7479975952eb6fabd0",
    "succeeded": 0,
    "failed": 0,
}
progress_lock = Lock()

# Werte aus .env laden und Variablen zuweisen
song_waittime = int(os.getenv("SONG_WAITTIME", 2))
table_name = os.getenv("TABLE_NAME", "company_info")
progress_file = os.getenv("PROGRESS_FILE", "songs_progress.json")
num_workers = int(os.getenv("NUM_WORKERS", 10))
num_batches = int(os.getenv("NUM_BATCHES", 2))
seq = os.getenv("SEQ", "False").lower() in ("true", "1")
piapi_key = os.getenv("PIAPI_KEY", "")
max_entries = int(os.getenv("MAX_ENTRIES", 80000))  # Maximal zu verarbeitende Einträge
song_semaphore = threading.Semaphore(int(os.getenv("SONG_SEMAPHORE", 1)))

claude_limit_reached = False
claude_retry_lock = threading.Lock()


class RateLimiter:
    def __init__(self, max_calls, period):
        self.calls = []
        self.max_calls = max_calls
        self.period = period
        self.lock = threading.Lock()

    def wait(self):
        with self.lock:
            now = time.time()
            # Remove calls that are outside the current period
            self.calls = [
                call_time for call_time in self.calls if call_time > now - self.period
            ]
            if len(self.calls) >= self.max_calls:
                # Need to wait until the oldest call is outside the period
                next_available_time = self.calls[0] + self.period
                sleep_time = next_available_time - now
                if sleep_time > 0:
                    logging.info(
                        f"Rate limit exceeded. Sleeping for {sleep_time:.2f} seconds."
                    )
                    time.sleep(sleep_time)
                now = time.time()
                self.calls = [
                    call_time
                    for call_time in self.calls
                    if call_time > now - self.period
                ]
            # Record the new call
            self.calls.append(now)


# Instantiate the rate limiter with 30 calls per 60 seconds
song_rate_limiter = RateLimiter(30, 60)
lyrics_rate_limiter = RateLimiter(40, 60)


# Lade Fortschritt
def load_progress():
    global progress
    """Lädt die letzte gespeicherte company_id vom Fortschritt."""
    try:
        with open(progress_file, "r") as f:
            progress = json.load(f)
            return progress
    except (FileNotFoundError, json.JSONDecodeError):
        return None  # Kein gespeicherter Fortschritt vorhanden


# Speichere Fortschritt
def save_progress(company_id=None, succeeded=False, failed=False):
    """Speichert die aktuelle company_id, succeeded_count und failed_count in einer Datei."""
    global progress
    with progress_lock:  # Threadsichere Sperre aktivieren
        # Fortschritt aktualisieren
        if company_id:
            progress["last_company_id"] = company_id
        if succeeded:
            progress["succeeded"] += 1
        if failed:
            progress["failed"] += 1

        # Fortschritt in die Datei schreiben
        with open(progress_file, "w") as f:
            json.dump(progress, f)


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


def get_song_ids_with_retry_piapi(task_id, max_attempts=30):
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
            logging.error(f"Song generation failed")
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
            logging.warning(f"`clips` is None or not a dictionary in attempt {attempt}")

        logging.info(f"Attempt {attempt} to get song IDs failed, retrying...")
        time.sleep(2)
        attempt += 1

    logging.error("Failed to retrieve song IDs after maximum attempts.")
    return None, "max_attempts_exceeded"


def get_song_url_with_retry_piapi(task_id, max_attempts=20):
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

        # Stelle sicher, dass `song_infos` kein `None` ist
        if song_infos is None:
            logging.warning("Keine Antwort von get_song_info_piapi erhalten")
            logging.warning(f"songtext task id: {task_id}")
            time.sleep(3)
            attempt += 1
            continue

        # Überprüfe den Status der Song-Generierung
        status = song_infos.get("data", {}).get("status", "Unknown status")
        if status == "failed":
            logging.info(f"Lyrics generation failed")
            return None, None, "failed"

        # Extrahiere Songtext und Titel, falls vorhanden
        songtext = song_infos.get("data", {}).get("output", {}).get("text")
        song_title = song_infos.get("data", {}).get("output", {}).get("title")

        if songtext and song_title:
            # logging.info(f"Got songtext after {attempt * 3} seconds")
            return songtext, song_title, "success"

        # Warte 3 Sekunden und versuche es erneut
        time.sleep(3)
        attempt += 1

    # Rückgabe von None, None, falls kein Songtext und Titel gefunden werden
    return None, None, "timeout"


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
                            return True
        else:
            print(
                f"Fehler beim Herunterladen der Datei. Status Code: {response.status_code}"
            )
            print(response.text)  # Fehlertext ausgeben
            return False
    except Exception as e:
        print(f"Es ist ein Fehler aufgetreten: {e}")
        return False


# Musik generieren und in DynamoDB speichern
def generate_and_store_music(entry, stop_event=None):
    global claude_limit_reached
    logging.info(f"starting generation for {entry['company_title']}")
    start_time = time.time()
    company_description = entry.get("company_description", "")
    try:
        # Worker-ID für den Dateinamen generieren
        worker_id = threading.current_thread().name
        # worker_id = current_process().name
        style = "Charts, Pop-Rock, Eingängig, Optimistisch"
        negative_style = "hard rock, metal"
        prompt = f"""
        Firmenmusik für "{entry['company_title']}" 
        aus Branche "{entry["industry"]}"
        auf deutsch.
        Firmenname am Anfang des 1. Vers nennen. 
        Stil ist {style}.

        {company_description}
        """
        # small_prompt = f"""
        # Firmenmusik für "{entry["company_title"]}"
        # aus Branche "{entry["industry"]}"
        # auf deutsch.
        # Firmenname am Anfang des 1. Vers nennen.
        # Stil ist {style}.
        # """
        # Songtext generieren
        # max_prompt_length = 1200
        # prompt = (
        #     prompt[:max_prompt_length] if len(prompt) > max_prompt_length else prompt
        # )
        # prompt = prompt.replace("massiv", "")
        # prompt = prompt.replace("Wände", "")

        max_attempts = 5
        wait_time = 2
        attempt = 0
        songtext, song_title = None, None
        status = ""

        while (songtext is None or song_title is None) and attempt < max_attempts:
            attempt += 1
            # logging.info(
            #     f"Attempt {attempt}/{max_attempts} to generate and retrieve song lyrics..."
            # )

            # Generiere Songtext-Task-ID
            # songtext_task_id = generate_songtext_piapi(
            #     small_prompt if status == "failed" else prompt
            # )

            logging.info(f"Generate lyrics with Claude attempt {attempt}...")

            # Verwende die Claude-API
            lyrics_rate_limiter.wait()
            songtext, status_code, retry_after_seconds = claude.generate_songtext(
                prompt
            )

            # Prüfe auf Rate-Limit und aktualisiere die globale Variable
            if status_code == 429:
                logging.warning(
                    f"Reached rate limit of Claude. sleeping for {retry_after_seconds}s"
                )
                with claude_retry_lock:
                    retry_after_seconds = int(retry_after_seconds)
                    time.sleep(retry_after_seconds)
                    continue
                # save_progress(failed=True)
                # stop_event.set()
                # return

            elif status_code == 529:
                logging.warning("claude overloaded. retrying...")
                logging.warning(f"sleeping for {wait_time}s...")
                time.sleep(wait_time)
                wait_time *= 2
                continue

            # Wenn das Claude-Limit erreicht ist, oder wir bereits wissen, dass es erreicht wurde
            # if claude_limit_reached:
            #     logging.info(f"Generating songtext with Piapi LLM attempt {attempt}...")
            #     lyrics_rate_limiter.wait()
            #     songtext = generate_songtext_piapi_llm(prompt)

            # songtext = generate_songtext_piapi(prompt)
            song_title = f"Firmensong {entry['company_title']}"
            max_title_length = 80
            song_title = (
                song_title[:max_title_length]
                if len(song_title) > max_title_length
                else song_title
            )

            if songtext and song_title:
                break
                # logging.info("generating lyrics...")
                # time.sleep(3)

                # Versuche, den Songtext und den Titel abzurufen
                # songtext, song_title, status = get_songtext_with_retry_piapi(
                #     songtext_task_id
                # )

                # Überprüfen, ob das Abrufen erfolgreich war
                # if not (songtext and song_title):
                #     logging.warning(
                #         f"Attempt: {attempt} Failed to retrieve lyrics and title, retrying the entire process..."
                #     )
            else:
                logging.warning(
                    f"error retrieving songtext for company ID {entry['company_id']}. retrying"
                )
                logging.warning(f"sleeping for {wait_time}s...")
                time.sleep(wait_time)
                wait_time *= 2

        if not songtext:
            # logging.error(f"error retrieving songtext for task ID {songtext_task_id}")
            logging.error(
                f"error retrieving songtext for company ID {entry['company_id']} after max attempts"
            )
            save_progress(failed=True)
            # if claude and piapi llm not works, stop the whole process
            if stop_event:
                if not stop_event.is_set():
                    logging.warning("Stopping all threads...")
                    stop_event.set()
            return

        songtext = "[Very Short Intro]\n" + songtext

        # Musikproduktion über Suno API
        max_retries = 3
        attempt = 0
        song_ids, status = None, None
        task_id = None

        while attempt < max_retries:
            attempt += 1
            if len(songtext) > 3000:
                songtext = songtext[:3000]
            # Musikgenerierung mit API starten
            task_id = generate_music_piapi(songtext, song_title, style, negative_style)

            if task_id:
                # Warte 30 Sekunden, bis das Streaming verfügbar ist
                logging.info(f"Generating song attempt {attempt}...")
                time.sleep(35)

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
                    break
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
            save_progress(failed=True)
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
            f"<FINISHED>: song generation completed: {entry['company_title']} {entry['company_id']}: {processing_time:.2f}"
        )
        # Fortschritt nach Abschluss speichern
        save_progress(entry["company_id"], succeeded=True)

    except Exception as e:
        logging.error(f"Fehler bei der Verarbeitung von {entry['company_id']}: {e}")
        logging.error("Stacktrace:")
        logging.error(traceback.format_exc())  # Stacktrace als String loggen
        save_progress(failed=True)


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


def update_songexcerpt(company_id, song_excerpt_url):
    # Aktuellen Unix-Timestamp erhalten (Sekunden seit 1. Januar 1970)
    current_timestamp = int(time.time())

    # Update in DynamoDB durchführen
    table = dynamodb.Table(table_name)
    table.update_item(
        Key={"company_id": company_id},
        UpdateExpression="SET song_excerpt_url = :excerpt",
        ExpressionAttributeValues={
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
    # with song_semaphore:
    try:
        song_rate_limiter.wait()
        response = requests.post(endpoint, headers=headers, json=data)

        # Überprüfen, ob ein Fehlercode vorliegt
        if response.status_code != 200:
            logging.warning(
                f"Fehler: Statuscode {response.status_code} - {response.text}"
            )
            return None

        response_data = response.json()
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

    with song_semaphore:
        try:
            song_rate_limiter.wait()
            response = requests.post(endpoint, headers=headers, json=data)
            response_data = response.json()
            time.sleep(song_waittime)
            task_id = response_data.get("data", {}).get("task_id", None)
            if task_id:
                return task_id
            else:
                logging.warning(f"Couldn't receive songtext_task_id: {response_data}")
                return None
        except Exception as e:
            logging.error(
                f"<generate_songtext_piapi> Es ist ein Fehler aufgetreten: {e}"
            )
            return []


def generate_songtext_piapi_llm(prompt):
    sys_prompt = """
Erstelle einen deutschen Songtext für die Firmeninfos, die du von mir bekommst. 
Der Text soll in einem inspirierenden, optimistischen Ton verfasst sein, sich reimen und den Unternehmensnamen im ersten Vers erwähnen. 
-> Kurze Sätze (max. 8 Wörter)!!!
-> 4-6 Sätze pro Vers
-> Reimende Sätze!
-> Verwende einfache Wörter!
-> Vermeide lange Wörter (max. 3 Silben)
-> Nimm den Teil aus dem Unternehmensnamen, der für den Song am wichtigsten ist. 
-> Halte dich bitte an das folgende Format und die Struktur:

[Verse] \n
[Verse 2]\n
[Chorus]\n
[Verse 3]\n
[Bridge] \n
[Chorus]\n\n

gib nur den songtext aus, nichts anderes
"""
    endpoint = "https://api.piapi.ai/v1/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {piapi_key}",
    }
    data = {
        "model": "claude-3-5-haiku-20241022",
        "max_tokens": 500,
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": prompt},
        ],
    }
    try:
        response = requests.post(endpoint, headers=headers, json=data, timeout=10)
        response_data = response.json()
        if response_data.get("choices") and len(response_data["choices"]) > 0:
            message = response_data["choices"][0].get("message")
            if message:
                songtext = message.get("content")
                start_index = songtext.lower().find("[verse")
                if start_index != -1:
                    songtext = songtext[start_index:]
                return songtext

        logging.warning(f"Couldn't receive songtext")
        return None

    except Exception as e:
        logging.error(f"<generate_songtext_piapi> Es ist ein Fehler aufgetreten: {e}")
        return []


def get_missing_songexcerpt(company):
    logging.info(f"adding missing song excerpt for: {company['company_id']}")
    worker_id = threading.current_thread().name
    unique_filename = f"{worker_id}_{uuid.uuid4().hex[:8]}_excerpt.mp3"
    excerpt_path = f"/tmp/{unique_filename}"

    song1_id = company.get("song1_id")
    song_url = f"https://cdn1.suno.ai/{song1_id}.mp3"
    excerpt_key = f"{song1_id}_excerpt.mp3"

    try:
        success = download_excerpt(song_url, excerpt_path, estimated_bitrate_kbps=192)
        if not success:
            update_dynamodb(
                company["company_id"],
                "missing",
                "missing",
                "missing",
                company["piapi_task_id"],
            )
            logging.info(f"<FAILED> for company ID: {company['company_id']}")
            return
        # Speichere den Excerpt in S3
        with open(excerpt_path, "rb") as excerpt_file:
            s3.put_object(Bucket="song-excerpts", Key=excerpt_key, Body=excerpt_file)

        # Erstelle die URL des Excerpts in S3
        excerpt_url = f"{s3.meta.endpoint_url}/song-excerpts/{excerpt_key}"
        # Entferne die temporäre Datei nach dem Hochladen
        os.remove(excerpt_path)

        update_songexcerpt(company["company_id"], excerpt_url)

        logging.info(f"<SUCCESS> for company ID: {company['company_id']}")

    except Exception as e:
        logging.error(f"Fehler bei der Verarbeitung von {company['company_id']}: {e}")
        logging.error("Stacktrace:")
        logging.error(traceback.format_exc())  # Stacktrace als String loggen


class JobManager:
    def __init__(self, companies, num_workers, only_excerpt):
        self.companies = companies
        self.num_workers = num_workers
        self.stop_event = threading.Event()
        self.job_queue = Queue()
        self.completed_jobs = 0
        self.shutdown_flag = False
        self.only_excerpt = only_excerpt

        # Fülle initial die Job-Queue
        for company in companies:
            self.job_queue.put(company)

        # Signal Handler registrieren
        self.setup_signal_handlers()

    def setup_signal_handlers(self):
        """Registriert Signal-Handler für graceful shutdown"""

        def signal_handler(signum, frame):
            signame = signal.Signals(signum).name
            logging.warning(
                f"\nSignal {signame} empfangen. Starte graceful shutdown..."
            )
            self.stop_event.set()
            self.shutdown_flag = True

        # SIGTERM (kill) und SIGINT (Ctrl+C) behandeln
        signal.signal(signal.SIGTERM, signal_handler)
        signal.signal(signal.SIGINT, signal_handler)

        # Unter Unix-Systemen auch SIGUSR1 für custom signals
        if hasattr(signal, "SIGUSR1"):
            signal.signal(signal.SIGUSR1, signal_handler)

    def shutdown(self, executor, active_jobs):
        """Führt einen sauberen Shutdown durch"""
        logging.info("\nFühre Shutdown aus...")

        # Warte auf aktive Jobs mit Timeout
        try:
            futures = [future for future, _ in active_jobs]
            if futures:
                logging.info(
                    f"Warte auf {len(futures)} aktive Jobs (max. 150 Sekunden)..."
                )
                done, not_done = wait(futures, timeout=150.0)

                if not_done:
                    logging.info(
                        f"{len(not_done)} Jobs konnten nicht rechtzeitig beendet werden."
                    )
                    for future in not_done:
                        future.cancel()

        except Exception as e:
            logging.error(f"Fehler beim Shutdown: {e}")
        finally:
            # Beende den Executor
            executor.shutdown(wait=False)
            logging.info("Shutdown abgeschlossen.")

    def worker(self, company):
        try:
            if self.stop_event.is_set():
                logging.info(f"Überspringe {company} - Stop-Event ist gesetzt")
                return
            if self.only_excerpt:
                if (
                    company.get("song1_id")
                    and company["song1_id"] != "missing"
                    and company["song_excerpt_url"] == "missing"
                    and company.get("piapi_task_id")
                ):
                    get_missing_songexcerpt(company)
            else:
                if not company.get("song1_id") or company.get("song1_id") == "missing":
                    # logging.info("company already has a song. skipping")
                    generate_and_store_music(company, self.stop_event)

            if self.stop_event.is_set():
                self.shutdown_flag = True
            self.completed_jobs += 1

        except Exception as e:
            logging.error(f"Fehler bei {company}: {e}")

    def process_jobs(self):
        active_jobs = []

        try:
            with ThreadPoolExecutor(max_workers=self.num_workers) as executor:
                with tqdm(total=self.job_queue.qsize()) as pbar:
                    while not self.shutdown_flag and not (
                        self.job_queue.empty() and len(active_jobs) == 0
                    ):
                        # Starte neue Jobs
                        while (
                            not self.job_queue.empty()
                            and len(active_jobs) < self.num_workers
                            and not self.stop_event.is_set()
                        ):
                            company = self.job_queue.get()
                            future = executor.submit(self.worker, company)
                            active_jobs.append((future, company))

                        # Überprüfe abgeschlossene Jobs mit Timeout
                        still_active = []
                        for future, company in active_jobs:
                            if future.done():
                                try:
                                    # Hole das Ergebnis - wird Exceptions werfen wenn der Job fehlgeschlagen ist
                                    future.result()
                                    pbar.update(1)
                                except Exception as e:
                                    logging.warning(
                                        f"Job für {company} ist fehlgeschlagen: {str(e)}"
                                    )
                            else:
                                still_active.append((future, company))

                        active_jobs = still_active

                    if self.shutdown_flag:
                        self.shutdown(executor, active_jobs)

        except KeyboardInterrupt:
            logging.info("\nKeyboardInterrupt empfangen...")
            self.stop_event.set()
            self.shutdown_flag = True
            self.shutdown(executor, active_jobs)

        finally:
            logging.info(
                f"\nVerarbeitet: {self.completed_jobs} von {len(self.companies)} Jobs"
            )
            if self.stop_event.is_set():
                remaining = len(self.companies) - self.completed_jobs
                logging.info(f"Übersprungen: {remaining} Jobs aufgrund des Stop-Events")


def test_lyrics():
    companies = db_helper.get_items_by_company_ids(
        ["sjflsdjfklds8979sdf7798sdf798ds7f"]
    )
    for companie in companies:
        style = "Charts, Pop-Rock, Eingängig, Optimistisch"
        prompt = f"""
        Firmenmusik für "{companie['company_title']}" 
        aus Branche "{companie['industry']}"
        auf deutsch.
        Firmenname am Anfang des 1. Vers nennen. 
        Stil ist {style}.

        {companie['company_description']}
        """

        songtext1, _ = claude.generate_songtext(prompt)
        songtext2 = generate_songtext_piapi_llm(prompt)
        print(songtext1)
        print(songtext2)


# Hauptprozess
def main():
    # test_lyrics()
    # return
    # companies = db_helper.get_items_by_company_ids(["e56a7349cf3cbc989cb9517463124834"])
    # for companie in companies:
    #     generate_and_store_music(companie)
    # return

    last_company_id = progress.get("last_company_id")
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

    # Optional: Bei Debug-Modus die Anzahl der Einträge begrenzen
    # companies = db_helper.fetch_all_items(limit=max_entries)
    ids = ["ede2daa1f2ac345435fe0f565c95af754"]
    companies = db_helper.get_items_by_company_ids(ids)
    only_excerpt = False
    manager = JobManager(companies, num_workers=num_workers, only_excerpt=only_excerpt)
    manager.process_jobs()
    # with tqdm(total=len(companies), desc="Processing Companies") as pbar:
    #     # ThreadPoolExecutor verwenden
    #     with ThreadPoolExecutor(max_workers=num_workers) as executor:
    #         # Jeder abgeschlossene Job aktualisiert den Fortschrittsbalken
    #         futures = [executor.submit(worker, company) for company in companies]
    #         for future in futures:
    #             future.result()  # Auf Abschluss des Jobs warten
    #             pbar.update(1)  # Fortschrittsbalken aktualisieren


if __name__ == "__main__":
    main()

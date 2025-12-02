import time
import logging
from datetime import datetime, timedelta
from firm_data_scraper.helper import db_helper

# Logging konfigurieren
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(message)s")

TARGET_ITEMS = 80000  # Zielanzahl der Items
CHECK_INTERVAL = 60 * 5  # Intervall in Sekunden (2 Minute)


def fetch_status():
    items = db_helper.fetch_all_items(
        limit=20000, start_company_id="5e143521e032f031de0222d2e6cc13c2"
    )

    count_todo = sum(
        1
        for item in items
        if (not item.get("song1_id") or item.get("song1_id") == "missing")
    )

    count_with_song1_id = sum(
        1
        for item in items
        if item.get("song1_id")
        and item["song1_id"] != "missing"
        and item.get("song_excerpt_url")
        and item["song_excerpt_url"] != "missing"
        and item.get("piapi_task_id")
    )

    count_with_missing_excerpt = sum(
        1
        for item in items
        if item.get("song1_id")
        and item["song1_id"] != "missing"
        and item["song_excerpt_url"] == "missing"
        and item.get("piapi_task_id")
    )

    count_with_missing_ids = sum(
        1
        for item in items
        if item.get("song1_id") == "missing" and item.get("piapi_task_id")
    )

    count_unprocessed = sum(
        1
        for item in items
        if not item.get("song1_id") and not item.get("piapi_task_id")
    )

    count_description = sum(1 for item in items if item.get("company_description"))

    logging.info(f"Items mit 'song1_id' und excerpt: {count_with_song1_id}")
    logging.info(f"Items mit missing excerpt: {count_with_missing_excerpt}")
    logging.info(f"Items mit missing ids: {count_with_missing_ids}")
    logging.info(f"unprocessed Items: {count_unprocessed}")
    logging.info(f"with description: {count_description}")
    logging.info(f"with todo: {count_todo}")


def fetch_and_check_items():
    # Holen aller Items in Intervallen und Berechnen des Fortschritts
    previous_count = 0
    previous_time = datetime.now()

    while True:
        # Items aus der DB holen
        items = db_helper.fetch_all_items(limit=50000)

        # Anzahl der Items mit "song1_id" prüfen
        count_with_song1_id = sum(
            1
            for item in items
            if item.get("song1_id")
            and item["song1_id"] != "missing"
            and item.get("piapi_task_id")
        )

        # Berechnung der Geschwindigkeit und verbleibenden Zeit
        current_time = datetime.now()
        time_diff = (
            current_time - previous_time
        ).total_seconds() / 60  # Minuten seit letztem Check
        new_items = count_with_song1_id - previous_count

        if time_diff > 0:
            speed = new_items / time_diff  # Items pro Minute
            remaining_items = max(TARGET_ITEMS - count_with_song1_id, 0)
            remaining_time = (
                timedelta(minutes=remaining_items / speed) if speed > 0 else "Unbekannt"
            )

            logging.info(f"Items mit 'song1_id': {count_with_song1_id}")
            logging.info(f"Geschwindigkeit: {speed:.2f} Items/Minute")
            logging.info(f"Verbleibende Zeit: {remaining_time}")

        # Werte für den nächsten Durchlauf speichern
        previous_count = count_with_song1_id
        previous_time = current_time

        # Wartezeit vor dem nächsten Check
        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    fetch_status()

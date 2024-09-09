import requests


def download_song_by_id(song_id):
    # Erstelle die URL für den Download basierend auf der Song-ID
    url = f"https://cdn1.suno.ai/{song_id}.mp3"

    # Erstelle den Dateinamen basierend auf der ID
    save_path = f"{song_id}.mp3"

    try:
        # Sende einen GET-Request, um die Datei herunterzuladen
        response = requests.get(url)
        response.raise_for_status()  # Überprüfe auf HTTP-Fehler

        # Speichere die Datei im angegebenen Pfad
        with open(save_path, "wb") as file:
            file.write(response.content)
        print(f"Datei erfolgreich heruntergeladen und gespeichert unter: {save_path}")

    except requests.exceptions.HTTPError as http_err:
        print(f"HTTP-Fehler: {http_err} - URL: {url}")
    except Exception as err:
        print(f"Ein Fehler ist aufgetreten: {err}")


def fetch_and_download_songs(api_response):
    # Durchlaufe alle Einträge in der API-Antwort und lade die jeweiligen Songs herunter
    for song in api_response:
        song_id = song.get("id")

        if song_id:
            download_song_by_id(song_id)
        else:
            print("Keine ID für diesen Song gefunden.")


# Beispiel für eine API-Antwort (ersetzt durch tatsächliche API-Antwort)
api_response = [
    {
        "id": "0636dd7d-1bbe-4917-8b27-7d5e6a818c5b",
        "title": "Silent Battlefield",
        "audio_url": "",  # Leere URL
    },
    {
        "id": "1fcd2c40-4d24-4fdc-87eb-2f016ede538d",
        "title": "Silent Battlefield",
        "audio_url": "",  # Leere URL
    },
]

# Rufe die Funktion mit der API-Antwort auf, um die Songs herunterzuladen
fetch_and_download_songs(api_response)

import requests
import time


def download_first_15_seconds(song_url, output_path, estimated_bitrate_kbps=128):
    start_time = time.time()
    try:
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

                        # Wenn wir genug Bytes für die ersten 15 Sekunden heruntergeladen haben, stoppen
                        if downloaded_bytes >= bytes_to_download:
                            print(
                                f"Download der ersten 15 Sekunden abgeschlossen. Bytes heruntergeladen: {downloaded_bytes}"
                            )
                            end_time = time.time()
                            processing_time = end_time - start_time
                            # Ausgabe der verarbeiteten Zeit
                            print(
                                f"Verarbeitung für download dauerte: {processing_time:.2f} Sekunden"
                            )
                            break
        else:
            print(
                f"Fehler beim Herunterladen der Datei. Status Code: {response.status_code}"
            )
            print(response.text)  # Fehlertext ausgeben
    except Exception as e:
        print(f"Es ist ein Fehler aufgetreten: {e}")


# Beispielaufruf
song_url = "https://cdn1.suno.ai/339d315c-899b-40bf-a190-cfed8845f167.mp3"
output_path = "first_15_seconds_audio.mp3"
download_first_15_seconds(song_url, output_path, estimated_bitrate_kbps=192)

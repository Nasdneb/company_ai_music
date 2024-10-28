from pydub import AudioSegment
import os


def create_snippet_with_fade_out(
    input_path, seconds=20, fade_out_duration=3000, bitrate="192k"
):
    # Ersetze das Tilde-Zeichen (~) mit dem tatsächlichen Home-Verzeichnis
    input_path = os.path.expanduser(input_path)

    # Lade die MP3-Datei
    audio = AudioSegment.from_mp3(input_path)

    # Definiere den Start und die Länge des Ausschnitts (in Millisekunden)
    start_time = 0  # Start bei 0 Sekunden
    end_time = seconds * 1000  # Sekunden

    # Schneide den Ausschnitt aus der MP3-Datei
    audio_snippet = audio[start_time:end_time]

    # Füge einen Fade-Out hinzu (z.B. über die letzten 3 Sekunden)
    audio_snippet = audio_snippet.fade_out(fade_out_duration)

    # Erstelle den Pfad für die gekürzte Version mit Fade-Out
    base, ext = os.path.splitext(input_path)
    output_path = f"{base}_snippet_fade{ext}"

    # Speichere den Ausschnitt als neue MP3-Datei mit erhöhter Bitrate
    audio_snippet.export(output_path, format="mp3", bitrate=bitrate)

    # Gib den Pfad zur gekürzten Version zurück
    return output_path


if __name__ == "__main__":
    create_snippet_with_fade_out("Ambar Hamburg.mp3")

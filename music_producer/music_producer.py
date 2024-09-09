import requests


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


# Beispielparameter
prompt = """
    [Verse 1]
    Tralla li tralla la
    hurra ich bin da!

    [Verse 2]
    Ich bin der tolle Muffler
    ich muff auch doll,
    jawoll jawoll!

    [Refrain]
    Ja ich kann springen bis london
    und flieg sogar zurück
    Doch niemand wird mich fangen
    das macht mich ganz verrückt!

    [Verse 3]
    Manchmal such ich sogar Käfer
    im grünen, grünen moorbergwald

    [Verse 4]
    Doch niemals wärd ich vom den schäfer
    hund ge-fressen!
    Juhuuu!
"""

tags = "childsong happy"
title = "Lustiges Kinderlied 2"

# Funktion aufrufen und die IDs der generierten Songs erhalten
song_ids = generate_music(
    prompt, tags, title, make_instrumental=False, wait_audio=False
)

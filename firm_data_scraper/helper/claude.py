import anthropic
from dotenv import load_dotenv
import os
import logging

import requests

# .env-Datei laden
load_dotenv("./.env.llm")
claude_api_key = os.getenv("ANTHROPIC_API_KEY", "")

client = anthropic.Anthropic(
    # defaults to os.environ.get("ANTHROPIC_API_KEY")
    api_key=claude_api_key,
)

system_prompt = """
Erstelle einen deutschen Songtext für die Firmeninfos, die du von mir bekommst. 
Der Text soll in einem inspirierenden, optimistischen Ton verfasst sein, sich reimen und den Unternehmensnamen im ersten Vers erwähnen. 
-> Kurze Sätze (max. 5 Wörter)!!!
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


def generate_songtext(prompt):
    url = "https://api.anthropic.com/v1/messages"  # Ersetze mit der richtigen API-URL
    headers = {
        "x-api-key": claude_api_key,  # Ersetze "YOUR_API_KEY" mit deinem tatsächlichen API-Schlüssel
        "anthropic-version": "2023-06-01",
        "Content-Type": "application/json",
    }

    data = {
        "model": "claude-3-haiku-20240307",
        "max_tokens": 500,
        "temperature": 0.2,
        "system": system_prompt,
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": prompt,
                    }
                ],
            }
        ],
    }

    # Sende die Anfrage an die API
    response = requests.post(url, headers=headers, json=data)

    # Überprüfen, ob die Anfrage erfolgreich war
    if response.status_code == 200:
        response_json = response.json()

        # Extrahiere den Textinhalt
        songtext = response_json["content"][0]["text"]
        start_index = songtext.lower().find("[verse")
        if start_index != -1:
            songtext = songtext[start_index:]
        # Rückgabe des Textinhalts und der verbleibenden Tokens
        return songtext, 200, 0
    elif response.status_code == 429:
        retry_after_seconds = response.headers.get("retry-after")
        return None, 429, retry_after_seconds
    else:
        logging.warning(f"claude.py: Fehler: {response.status_code}")
        return None, response.status_code, 0

import multiprocessing
from anthropic import AnthropicVertex
import vertexai
from vertexai.generative_models import GenerativeModel, SafetySetting
import os
import random
import threading
import time
import logging


os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = os.path.expanduser(
    "~/credentials/google_vertex.json"
)

# Definierte Regionen in Europa für Vertex AI
REGIONS = [
    "europe-central2",  # Warschau
    "europe-north1",  # Finnland
    "europe-southwest1",  # Madrid
    "europe-west1",  # Belgien
    "europe-west2",  # London
    "europe-west3",  # Frankfurt
    "europe-west4",  # Niederlande
    "europe-west6",  # Niederlande
    "europe-west8",  # Niederlande
    "europe-west9",  # Niederlande
]


def init_vertex_ai_for_region(region):
    """Initialisiert Vertex AI für eine bestimmte Region."""
    project_id = os.getenv("GOOGLE_CLOUD_PROJECT_ID", "resounding-key-440715-b6")
    vertexai.init(project=project_id, location=region)


# System-Prompt definieren
system_prompt_summary = """Du erhältst von mir Firmeninfos und generierst daraus einen Text nach folgendem Muster:

Schreibe eine Kurzbeschreibung über das Unternehmen, die relevant ist, um für das Unternehmen eine Firmenmusik zu erstellen. 
Die Beschreibung sollte enthalten:
- Werte der Firma
- Tradition der Firma
- Slogans oder Mottos (falls vorhanden)

Die Länge soll zwischen 1500 und 2000 Zeichen betragen.

-> Wenn du keine relevante Zusammenfassung für die Songerstellung anfertigen kannst, antworte: <n/a>

-> Falls die Beschreibung nicht zu der Firma "{company_title}" aus der Branche "{company_industry}" passt, antworte ebenfalls: <n/a>

"""

system_prompt_songtext = """
Erstelle einen deutschen Songtext für die Firmeninfos, 
die du von mir bekommst. Der Text soll in einem inspirierenden, 
optimistischen Ton verfasst sein und den Unternehmensnamen im ersten Vers erwähnen. 
Nimm den Teil aus dem Unternehmensnamen, der für den Song am wichtigsten ist.
Halte dich bitte an das folgende Format und die Struktur:

[Verse] 
[Verse 2]
[Chorus]
[Verse 3]
[Bridge] 
[Chorus]
"""

# Sicherheits- und Generierungsparameter einmal definieren
generation_config = {
    "max_output_tokens": 8192,
    "temperature": 1,
    "top_p": 0.95,
}

safety_settings = [
    SafetySetting(
        category=SafetySetting.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
        threshold=SafetySetting.HarmBlockThreshold.OFF,
    ),
    SafetySetting(
        category=SafetySetting.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
        threshold=SafetySetting.HarmBlockThreshold.OFF,
    ),
    SafetySetting(
        category=SafetySetting.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
        threshold=SafetySetting.HarmBlockThreshold.OFF,
    ),
    SafetySetting(
        category=SafetySetting.HarmCategory.HARM_CATEGORY_HARASSMENT,
        threshold=SafetySetting.HarmBlockThreshold.OFF,
    ),
]


# Zusammenfassungsfunktion
def generate_summary(text, company_title, company_industry):
    region = random.choice(REGIONS)
    init_vertex_ai_for_region(region)

    # Modell mit dem System-Prompt laden
    formated_prompt = system_prompt_summary.format(
        company_title=company_title,
        company_industry=company_industry,
    )
    model = GenerativeModel(
        "gemini-1.5-flash-002",
        system_instruction=[formated_prompt],
    )

    # Generiere die Antwort auf der Grundlage des Textes
    response = model.generate_content(
        [text],
        generation_config=generation_config,
        safety_settings=safety_settings,
        stream=False,
    )

    # Ausgabe der generierten Antwort
    summary = (
        response.text
    )  # Da `response` kein iterable ist, greifen wir direkt auf `.text` zu
    return summary


# Zusammenfassungsfunktion
def generate_songtext_claude(prompt):
    system_prompt = """
Erstelle einen deutschen Songtext für die Firmeninfos, die du von mir bekommst. 
Der Text soll in einem inspirierenden, optimistischen Ton verfasst sein, sich reimen und den Unternehmensnamen im ersten Vers erwähnen. 
Kurze Sätze (max. 5 Wörter)!
Verwende einfache Wörter!
Vermeide lange Wörter (max. 3 Silben)
Nimm den Teil aus dem Unternehmensnamen, der für den Song am wichtigsten ist. 
Halte dich bitte an das folgende Format und die Struktur:

[Verse] \n
[Verse 2]\n
[Chorus]\n
[Verse 3]\n
[Bridge] \n
[Chorus]\n\n

gib nur den songtext aus
"""
    region = random.choice(REGIONS)
    project_id = os.getenv("GOOGLE_CLOUD_PROJECT_ID", "resounding-key-440715-b6")
    client = AnthropicVertex(region=region, project_id=project_id)

    message = client.messages.create(
        max_tokens=1024,
        messages=[
            {
                "role": "system",
                "content": system_prompt,
            },
            {
                "role": "user",
                "content": prompt,
            },
        ],
        model="claude-3-haiku@20240307",
    )
    return message

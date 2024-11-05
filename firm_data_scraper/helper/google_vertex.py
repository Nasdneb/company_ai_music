import vertexai
from vertexai.generative_models import GenerativeModel, SafetySetting
import os
import random
import threading
import time
import logging

# Set your desired rate limit for Google Vertex AI calls
MAX_VERTEX_CALLS_PER_MINUTE = 200


def rate_limited(max_calls_per_minute):
    interval = 60.0 / max_calls_per_minute
    lock = threading.Lock()
    last_time_called = [0.0]

    def decorator(func):
        def wrapper(*args, **kwargs):
            with lock:
                elapsed = time.time() - last_time_called[0]
                wait_time = interval - elapsed
                if wait_time > 0:
                    logging.debug(
                        f"Rate limiter active. Sleeping for {wait_time:.2f} seconds."
                    )
                    time.sleep(wait_time)
                last_time_called[0] = time.time()
            return func(*args, **kwargs)

        return wrapper

    return decorator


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
    vertexai.init(project="resounding-key-440715-b6", location=region)


# System-Prompt definieren
system_prompt = """Du erhältst von mir Firmeninfos und generierst daraus einen Text nach folgendem Muster:

Schreibe eine Kurzbeschreibung über das Unternehmen, die relevant ist, um für das Unternehmen eine Firmenmusik zu erstellen. 
Die Beschreibung sollte enthalten:
- Werte der Firma
- Tradition der Firma
- Slogans oder Mottos (falls vorhanden)

Die Länge soll zwischen 1500 und 2000 Zeichen betragen.

-> Wenn du keine relevante Zusammenfassung für die Songerstellung anfertigen kannst, antworte: <n/a>

-> Falls die Beschreibung nicht zu der Firma "{company_title}" aus der Branche "{company_industry}" passt, antworte ebenfalls: <n/a>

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
# Apply the rate_limited decorator to the generate_summary function
@rate_limited(MAX_VERTEX_CALLS_PER_MINUTE)
def generate_summary(text, company_title, company_industry):
    region = random.choice(REGIONS)
    init_vertex_ai_for_region(region)

    # Modell mit dem System-Prompt laden
    formated_prompt = system_prompt.format(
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

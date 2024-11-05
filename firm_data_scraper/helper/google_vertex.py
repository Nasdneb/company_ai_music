import multiprocessing
import vertexai
from vertexai.generative_models import GenerativeModel, SafetySetting
import os
import random
import threading
import time
import logging
from functools import wraps


def rate_limited(max_calls_per_minute):
    """Ein Decorator, der einen kontinuierlichen Rate Limiter mit Semaphore implementiert."""
    manager = multiprocessing.Manager()
    semaphore = manager.Semaphore(max_calls_per_minute)  # Startet mit 200

    # Refill-Intervall für 200 Anfragen pro Minute
    refill_interval = 60 / max_calls_per_minute

    def refill_tokens():
        while True:
            time.sleep(refill_interval)
            with semaphore._Semaphore__cond:  # Zugriff auf internen Zähler der Semaphore
                if semaphore._value < max_calls_per_minute:
                    semaphore.release()  # Füge ein Token hinzu
                    logging.info("Token refilled.")
                else:
                    logging.info("Max token limit reached; no refill needed.")

    # Startet den Refill-Thread
    refill_thread = multiprocessing.Process(target=refill_tokens)
    refill_thread.daemon = True
    refill_thread.start()

    # Der eigentliche Decorator
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            while not semaphore.acquire(
                timeout=0.1
            ):  # Warte, bis ein Token verfügbar ist
                logging.info("Waiting for token...")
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
@rate_limited(200)  # Limitiert auf 200 Aufrufe pro Minute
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

import base64
import vertexai
from vertexai.generative_models import GenerativeModel, SafetySetting
import os

os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = os.path.expanduser(
    "~/credentials/google_vertex.json"
)


# Vertex AI einmalig initialisieren
vertexai.init(project="resounding-key-440715-b6", location="europe-southwest1")

# System-Prompt definieren
system_prompt = """Du erhältst von mir Firmeninfos und generierst daraus einen Text nach folgendem Muster:

Schreibe eine Kurzbeschreibung über das Unternehmen, die relevant ist, um für das Unternehmen eine Firmenmusik zu erstellen. 
Die Beschreibung sollte enthalten:
- Werte der Firma
- Tradition der Firma
- Slogans oder Mottos (falls vorhanden)

Die Länge soll zwischen 1500 und 2000 Zeichen betragen."""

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
def generate_summary(text):
    # Modell mit dem System-Prompt laden
    model = GenerativeModel("gemini-1.5-flash-002", system_instruction=[system_prompt])

    # Generiere die Antwort auf der Grundlage des Textes
    responses = model.generate_content(
        [text],
        generation_config=generation_config,
        safety_settings=safety_settings,
        stream=True,
    )

    # Ausgabe der generierten Antwort
    summary = ""
    for response in responses:
        summary += response.text
    return summary

import anthropic
from dotenv import load_dotenv
import os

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


def generate_songtext(prompt):
    message = client.messages.create(
        model="claude-3-haiku-20240307",
        max_tokens=1000,
        temperature=0.2,
        system=system_prompt,
        messages=[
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
    )
    return message.content[0].text

# Company AI Music Project

Ein automatisiertes System zur Generierung von Firmenmusik mit Hilfe von KI. Das Projekt kombiniert Web-Scraping, KI-gestützte Textgenerierung und Musikproduktion, um maßgeschneiderte Songs für Unternehmen zu erstellen.

## 🎯 Übersicht

Dieses Projekt besteht aus drei Hauptkomponenten:

1. **Firm Data Scraper**: Sammelt Unternehmensdaten von verschiedenen Quellen (Gelbeseiten, Örtliche)
2. **Music Producer**: Generiert Songtexte mit KI und erstellt Musik mit Suno API
3. **Emailer**: Versendet E-Mails an Unternehmen mit ihren generierten Songs

## 🏗️ Projektstruktur

```
company_ai_music_project/
├── firm_data_scraper/      # Web-Scraping und Datenverarbeitung
│   ├── gelbeseiten_scraper.py
│   ├── oertliche_scraper.py
│   ├── helper/             # Hilfsfunktionen
│   │   ├── claude.py        # Claude API Integration
│   │   ├── google_vertex.py # Google Vertex AI Integration
│   │   ├── db_helper.py    # DynamoDB Helper
│   │   └── ...
│   └── config.json         # Konfigurationsdatei
├── music_producer/          # Musikgenerierung
│   └── music_producer.py   # Hauptlogik für Song-Generierung
├── emailer/                 # E-Mail-Versand
│   ├── sendgrid_emailer.py
│   ├── SES_mailer.py
│   └── email_checker.py
└── requirements.txt        # Python-Abhängigkeiten
```

## 🚀 Installation

### Voraussetzungen

- Python 3.8 oder höher
- AWS Account (für DynamoDB und S3)
- API Keys für:
  - PiAPI (Suno API)
  - Anthropic Claude
  - Google Cloud (Vertex AI)
  - SendGrid oder AWS SES (optional)
  - Mailjet (optional)

### Setup

1. **Repository klonen**
   ```bash
   git clone <repository-url>
   cd company_ai_music_project
   ```

2. **Virtuelle Umgebung erstellen**
   ```bash
   python -m venv venv
   source venv/bin/activate  # Auf Windows: venv\Scripts\activate
   ```

3. **Abhängigkeiten installieren**
   ```bash
   pip install -r requirements.txt
   ```

4. **Umgebungsvariablen konfigurieren**
   
   Erstelle eine `.env.music_production` Datei im Hauptverzeichnis:
   ```bash
   cp .env.example .env.music_production
   ```
   
   Bearbeite die Datei und füge deine API-Keys ein:
   ```env
   # Music Producer Configuration
   PIAPI_KEY=your_piapi_api_key_here
   ANTHROPIC_API_KEY=your_anthropic_api_key_here
   
   # AWS Configuration
   AWS_ACCESS_KEY_ID=your_aws_access_key_id
   AWS_SECRET_ACCESS_KEY=your_aws_secret_access_key
   AWS_DEFAULT_REGION=eu-north-1
   
   # Google Cloud Configuration
   GOOGLE_CLOUD_PROJECT_ID=your_google_cloud_project_id
   GOOGLE_APPLICATION_CREDENTIALS=~/credentials/google_vertex.json
   
   # Weitere Konfigurationen...
   ```

5. **Proxy-Konfiguration (optional)**
   
   Bearbeite `firm_data_scraper/config.json` oder `firm_data_scraper/oertliche_config.ini`:
   ```json
   {
     "proxy_config": {
       "username": "your_proxy_username",
       "password": "your_proxy_password",
       "endpoint": "de.smartproxy.com",
       "port": "20001"
     }
   }
   ```

## 📖 Verwendung

### Firm Data Scraper

Unternehmensdaten von verschiedenen Quellen sammeln:

```bash
# Gelbeseiten Scraper
python -m firm_data_scraper.gelbeseiten_scraper

# Örtliche Scraper
python -m firm_data_scraper.oertliche_scraper
```

### Music Producer

Musik für Unternehmen generieren:

```bash
python -m music_producer.music_producer
```

Die Konfiguration erfolgt über Umgebungsvariablen in `.env.music_production`:

- `NUM_WORKERS`: Anzahl paralleler Worker (Standard: 10)
- `MAX_ENTRIES`: Maximale Anzahl zu verarbeitender Einträge
- `SEQ`: Sequentielle Verarbeitung (True/False)

### Emailer

E-Mails an Unternehmen versenden:

```bash
# SendGrid
python -m emailer.sendgrid_emailer

# AWS SES
python -m emailer.SES_mailer
```

## 🔧 Konfiguration

### DynamoDB Tabelle

Das Projekt verwendet eine DynamoDB-Tabelle namens `company_info` (Standard) mit folgender Struktur:

- `company_id` (Primary Key)
- `company_title`
- `industry`
- `company_description`
- `email`
- `song1_id`
- `song2_id`
- `song_excerpt_url`
- `song_produced`
- `piapi_task_id`

### S3 Bucket

Song-Excerpts werden in einem S3-Bucket namens `song-excerpts` gespeichert.

## 🔐 Sicherheit

**WICHTIG**: Alle sensiblen Daten (API-Keys, Passwörter) müssen über Umgebungsvariablen bereitgestellt werden. 

- `.env` Dateien sind in `.gitignore` ausgeschlossen
- Verwende niemals echte Credentials in der Codebasis
- Nutze `.env.example` als Vorlage für deine eigene `.env` Datei

## 📝 Umgebungsvariablen

Eine vollständige Liste aller benötigten Umgebungsvariablen findest du in `.env.example`.

### Wichtige Variablen:

- `PIAPI_KEY`: API-Key für PiAPI (Suno)
- `ANTHROPIC_API_KEY`: API-Key für Claude
- `GOOGLE_CLOUD_PROJECT_ID`: Google Cloud Projekt-ID
- `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`: AWS Credentials
- `MAILJET_API_KEY` / `MAILJET_API_SECRET`: Mailjet Credentials (optional)
- `SENDGRID_API_KEY`: SendGrid API-Key (optional)

## 🛠️ Entwicklung

### Code-Struktur

- **firm_data_scraper/**: Web-Scraping und Datenverarbeitung
- **music_producer/**: KI-gestützte Musikgenerierung
- **emailer/**: E-Mail-Versand-Funktionalität

### Testing

```bash
# Beispiel-Tests ausführen
python -m firm_data_scraper.test.exclude_test
python -m firm_data_scraper.test.url_email_test
```

## 📊 Features

- ✅ Automatisches Web-Scraping von Unternehmensdaten
- ✅ KI-gestützte Generierung von Firmenbeschreibungen
- ✅ Automatische Songtext-Generierung mit Claude/Vertex AI
- ✅ Musikproduktion mit Suno API
- ✅ Parallele Verarbeitung mit Threading
- ✅ Fortschritts-Tracking und Resume-Funktionalität
- ✅ Rate-Limiting für API-Calls
- ✅ DynamoDB und S3 Integration

## 🤝 Beitragen

Beiträge sind willkommen! Bitte stelle sicher, dass:

1. Alle Credentials entfernt wurden
2. Code den bestehenden Stilrichtlinien folgt
3. Tests hinzugefügt wurden für neue Features

## 📄 Lizenz

Dieses Projekt ist unter der MIT-Lizenz lizenziert. Siehe [LICENSE](LICENSE) Datei für Details.

## 🙏 Danksagungen

- Suno für die Musikgenerierungs-API
- Anthropic für Claude API
- Google für Vertex AI

## ⚠️ Hinweise

- Das Projekt verwendet externe APIs, die Kosten verursachen können
- Rate-Limits werden automatisch verwaltet, aber achte auf API-Quoten
- Proxy-Konfiguration ist optional, kann aber für große Scraping-Operationen empfohlen werden


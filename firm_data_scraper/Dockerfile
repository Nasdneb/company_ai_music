# Wählen Sie ein Basis-Image
FROM python:3.9

# Installieren Sie notwendige Python-Pakete
RUN pip install boto3

# Arbeitsverzeichnis im Container erstellen
WORKDIR /app

# Kopieren Sie den lokalen Code in das Arbeitsverzeichnis im Container
COPY . /app

# Standardkommando zum Ausführen des Python-Skripts
CMD ["python", "your_script.py"]

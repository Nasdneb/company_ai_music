import time
import boto3
import logging

# DynamoDB Client initialisieren
dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(
    "company_info"
)  # Tabellenname kann konfigurierbar gemacht werden


class CustomerInfo:
    def __init__(self, company_id, email, company_title, industry, url):
        self.company_id = company_id
        self.email = email
        self.company_title = company_title
        self.industry = industry
        self.url = url
        self.timestamp = int(time.time())
        self.status = "unprocessed"
        self.song_full_url = ""
        self.song_excerpt_url = ""
        self.email_round_1_sent = 0
        self.email_round_2_sent = 0
        self.purchase_started = False
        self.purchase_completed = False

    def save_to_dynamodb(self, debug=False):
        try:
            # Prüfe, ob die Firma bereits in der Tabelle existiert
            response = table.get_item(Key={"company_id": self.company_id})
            if "Item" in response:
                logging.info(f"Firma bereits vorhanden: {self.company_title}")
            else:
                # Speichere die neue Firma mit den Attributen
                if not debug:
                    table.put_item(Item=self.to_dict())
                logging.info(f"Firma gespeichert: {self.company_title}")
        except Exception as e:
            logging.error(f"Fehler beim Speichern der Firma in DynamoDB: {str(e)}")

    def to_dict(self):
        # Konvertiert die Objektattribute in ein Dictionary, um in DynamoDB gespeichert zu werden
        return {
            "company_id": self.company_id,
            "email": self.email,
            "company_title": self.company_title,
            "industry": self.industry,
            "timestamp": self.timestamp,
            "url": self.url,
            "status": self.status,
            "song_full_url": self.song_full_url,
            "song_excerpt_url": self.song_excerpt_url,
            "email_round_1_sent": self.email_round_1_sent,
            "email_round_2_sent": self.email_round_2_sent,
            "purchase_started": self.purchase_started,
            "purchase_completed": self.purchase_completed,
        }

    def update_song_links(self, full_song_url, excerpt_song_url):
        try:
            table.update_item(
                Key={"company_id": self.company_id},
                UpdateExpression="SET song_full_url = :full_url, song_excerpt_url = :excerpt_url",
                ExpressionAttributeValues={
                    ":full_url": full_song_url,
                    ":excerpt_url": excerpt_song_url,
                },
            )
            logging.info(f"Song-Links aktualisiert für {self.company_id}")
        except Exception as e:
            logging.error(
                f"Fehler beim Aktualisieren der Song-Links für {self.company_id}: {str(e)}"
            )

    def update_email_round(self, round_number):
        if round_number == 1:
            update_expression = "SET email_round_1_sent = email_round_1_sent + :inc"
        elif round_number == 2:
            update_expression = "SET email_round_2_sent = email_round_2_sent + :inc"
        else:
            logging.error("Ungültige E-Mail-Runde")
            return

        try:
            table.update_item(
                Key={"company_id": self.company_id},
                UpdateExpression=update_expression,
                ExpressionAttributeValues={":inc": 1},
            )
            logging.info(
                f"E-Mail-Runde {round_number} aktualisiert für {self.company_id}"
            )
        except Exception as e:
            logging.error(
                f"Fehler beim Aktualisieren der E-Mail-Runde für {self.company_id}: {str(e)}"
            )

    def update_purchase_status(self, started=False, completed=False):
        update_expressions = []
        expression_values = {}

        if started:
            update_expressions.append("SET purchase_started = :started")
            expression_values[":started"] = True

        if completed:
            update_expressions.append("SET purchase_completed = :completed")
            expression_values[":completed"] = True

        if update_expressions:
            try:
                table.update_item(
                    Key={"company_id": self.company_id},
                    UpdateExpression=", ".join(update_expressions),
                    ExpressionAttributeValues=expression_values,
                )
                logging.info(f"Kaufstatus aktualisiert für {self.company_id}")
            except Exception as e:
                logging.error(
                    f"Fehler beim Aktualisieren des Kaufstatus für {self.company_id}: {str(e)}"
                )

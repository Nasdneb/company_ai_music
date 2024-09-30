import boto3
from boto3.dynamodb.conditions import Key


# Annahme: Dies ist die Funktion, die getestet wird
def is_company_unique(email, table):
    """
    Überprüft, ob eine E-Mail eindeutig ist, basierend auf der E-Mail-GSI in der echten DynamoDB-Tabelle.
    """
    if not email:
        print("Keine E-Mail für den Eindeutigkeits-Check bereitgestellt.")
        return False

    # Suche nach dem Eintrag in der Tabelle unter Nutzung des E-Mail-GSI
    response = table.query(
        IndexName="email-index",  # GSI-Index für die E-Mail (achte auf den korrekten GSI-Namen in deiner Tabelle)
        KeyConditionExpression=Key("email").eq(email),
    )

    # Rückgabe, ob das Unternehmen basierend auf der E-Mail eindeutig ist
    return response["Count"] == 0


def test_is_company_unique():
    # Verbindung zu deiner echten DynamoDB-Tabelle herstellen
    dynamodb = boto3.resource("dynamodb")  # Ändere die Region falls nötig
    table = dynamodb.Table("company_info")  # Deine Tabelle "company_info"

    # Test mit einer neuen, noch nicht existierenden E-Mail
    email = "newuser@example.com"
    result = is_company_unique(email, table)
    print(
        f"Test mit neuer E-Mail: {email} -> {'Eindeutig' if result else 'Existiert bereits'}"
    )

    # Test mit einer bereits existierenden E-Mail
    email = "info@bst-sportwagen.de"  # Verwende eine E-Mail, die in deiner echten Tabelle vorhanden ist
    result = is_company_unique(email, table)
    print(
        f"Test mit bestehender E-Mail: {email} -> {'Eindeutig' if result else 'Existiert bereits'}"
    )

    # Test mit leerer E-Mail
    email = ""
    result = is_company_unique(email, table)
    print(f"Test mit leerer E-Mail -> {'Eindeutig' if result else 'Ungültige E-Mail'}")


if __name__ == "__main__":
    test_is_company_unique()

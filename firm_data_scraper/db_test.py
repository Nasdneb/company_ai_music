import boto3
from botocore.exceptions import NoCredentialsError, PartialCredentialsError

# Erstellen eines DynamoDB-Clients in der Region Stockholm (eu-north-1)
dynamodb = boto3.resource("dynamodb", region_name="eu-north-1")

# Verbinden mit der Tabelle 'companies'
table = dynamodb.Table("companies")

# Daten für den neuen Eintrag
new_company = {
    "CompanyID": "12345",  # Beispiel-ID, in der Praxis sollte dies einzigartig sein
    "CompanyName": "TestCompany",
}


def add_company_to_db(company):
    try:
        response = table.put_item(Item=company)
        return response
    except NoCredentialsError:
        print("Credentials not available")
        return None
    except PartialCredentialsError:
        print("Incomplete credentials provided")
        return None
    except Exception as e:
        print(f"An error occurred: {e}")
        return None


# Eintrag in die Tabelle schreiben
response = add_company_to_db(new_company)

if response:
    print("Eintrag erfolgreich hinzugefügt:")
    print(response)
else:
    print("Fehler beim Hinzufügen des Eintrags.")

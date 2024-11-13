from mailjet_rest import Client
import boto3
import urllib.parse

# Mailjet-API-Schlüssel und Secret aus Umgebungsvariablen
api_key = "REMOVED_MAILJET_API_KEY"
api_secret = "REMOVED_MAILJET_API_SECRET"


beatwizard_id = "ede2daa1f2ac345435fe0f565c95af754"
ben_id = "Jflsdlfjsd89u98sdfdsf980334lkjljf34j"
gus_id = "sjflsdjfklds8979sdf7798sdf798ds7f"

dynamodb = boto3.resource("dynamodb", region_name="eu-north-1")
mailjet = Client(auth=(api_key, api_secret), version="v3.1")
from_email = "info@beatwizard.de"
from_name = "Beatwizard"


def get_variables_from_dynamodb(company_id):
    table = dynamodb.Table("company_info")
    response = table.get_item(Key={"company_id": company_id})
    if "Item" in response:
        item = response["Item"]
        return (
            item.get("email"),
            {
                "song_excerpt_url": item.get("song_excerpt_url", ""),
                "company_id": company_id,
                "company_title": urllib.parse.quote(item.get("company_title", "")),
                "industry": urllib.parse.quote(item.get("industry", "")),
                "email": item.get("email", ""),
            },
        )
    else:
        raise ValueError(f"Company ID {company_id} not found in DynamoDB")


def send_offer_email(to_email, variables):
    data = {
        "Messages": [
            {
                "From": {"Email": from_email, "Name": from_name},
                "To": [{"Email": to_email}],
                "TemplateID": 6463037,
                "TemplateLanguage": True,
                "Variables": variables,
            }
        ]
    }
    result = mailjet.send.create(data=data)
    return result.status_code, result.json()


# Beispielaufruf
ids = [beatwizard_id]
for id in ids:
    email, variables = get_variables_from_dynamodb(id)
    print(f"variables: {variables}")
    print(f"email: {email}")
    status, response = send_offer_email(email, variables)
    print(f"Status: {status}")
    print(response)

import boto3
from botocore.exceptions import ClientError
import json
import logging

# Konfigurieren Sie das Logging
logger = logging.getLogger()
logger.setLevel(logging.INFO)

# DynamoDB client
dynamodb = boto3.resource("dynamodb", region_name="eu-north-1")
table = dynamodb.Table("company_info")

# S3 client mit korrektem Endpunkt
s3 = boto3.client(
    "s3", region_name="eu-north-1", endpoint_url="https://s3.eu-north-1.amazonaws.com"
)


def lambda_handler(event, context):
    company_id = event["queryStringParameters"]["company_id"]
    song_url = event["queryStringParameters"]["song_url"]

    logger.info(f"Received request for company_id: {company_id}, song_url: {song_url}")

    try:
        response = table.get_item(Key={"company_id": company_id})
        logger.info(f"DynamoDB response: {response}")
    except ClientError as e:
        logger.error(f"Error fetching data from DynamoDB: {str(e)}")
        return {"statusCode": 500, "body": json.dumps(f"Error fetching data: {str(e)}")}

    if "Item" in response:
        song_uri = response["Item"]["song_url"]
        logger.info(f"Retrieved song_uri from DynamoDB: {song_uri}")

        bucket_name = song_uri.split("/")[2]
        key = "/".join(song_uri.split("/")[3:])
        logger.info(f"Extracted bucket_name: {bucket_name}, key: {key}")

        if song_url == song_uri:
            try:
                signed_url = s3.generate_presigned_url(
                    "get_object",
                    Params={
                        "Bucket": bucket_name,
                        "Key": key,
                        "ResponseContentDisposition": "attachment; filename={}".format(
                            key.split("/")[-1]
                        ),  # Erzwingt den Download
                    },
                    ExpiresIn=3600,
                )
                logger.info(
                    f"Generated pre-signed URL with download headers: {signed_url}"
                )

                return {
                    "statusCode": 200,
                    "body": json.dumps({"download_url": signed_url}),
                }
            except ClientError as e:
                logger.error(f"Error generating signed URL: {str(e)}")
                return {
                    "statusCode": 500,
                    "body": json.dumps(f"Error generating signed URL: {str(e)}"),
                }

        else:
            logger.warning(
                f"Invalid song ID. Expected: {song_uri}, Received: {song_url}"
            )
            return {"statusCode": 403, "body": json.dumps("Invalid song ID")}
    else:
        logger.warning(f"Customer ID not found: {company_id}")
        return {"statusCode": 404, "body": json.dumps("Customer ID not found")}


# Für lokales Testen
if __name__ == "__main__":
    event = {
        "queryStringParameters": {
            "company_id": "ede2daa1f2ac345435fe0f565c95af754",
            "song_url": "s3://company-songs/haarmoniquemelodie.mp3",
        }
    }
    print(lambda_handler(event, None))

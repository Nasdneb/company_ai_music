import boto3
from botocore.exceptions import ClientError

def lambda_handler(event, context):
    s3_client = boto3.client('s3')
    bucket_name = 'company-songs'
    
    # DynamoDB client
    dynamodb = boto3.resource("dynamodb")
    table = dynamodb.Table("company_info")
    
    company_id = event["queryStringParameters"]["company_id"]
    object_key = event["queryStringParameters"]["object_key"]
    
    expiration = event.get('expiration', 3600)  # Default to 1 hour if not provided

    if not object_key:
        return {
            'statusCode': 400,
            'body': "Error: 'object_key' is required in the event"
        }
        
    try:
        response = table.get_item(Key={"company_id": company_id})
        logger.info(f"DynamoDB response: {response}")
    except ClientError as e:
        logger.error(f"Error fetching data from DynamoDB: {str(e)}")
        return {"statusCode": 500, "body": json.dumps(f"Error fetching data: {str(e)}")}

    if "Item" in response:
            db_key = response["Item"]["song_url"]
            logger.info(f"Retrieved song_uri from DynamoDB: {db_key}")


        if db_key == object_key:
            
            try:
                
                presigned_url = s3_client.generate_presigned_url('get_object',
                                                                 Params={'Bucket': bucket_name,
                                                                         'Key': object_key},
                                                                 ExpiresIn=expiration)
                return {
                    'statusCode': 200,
                    'body': presigned_url
                }
    except ClientError as e:
        return {
            'statusCode': 500,
            'body': f"Error generating presigned URL: {str(e)}"
        }

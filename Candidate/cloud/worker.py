import os

import boto3


dynamodb = boto3.client("dynamodb")


def handler(event, _context):
    job_id = event.get("job_id")
    page_no = event.get("page_no")
    if not isinstance(job_id, str) or not job_id.strip():
        raise ValueError("job_id must be a non-empty string")
    if type(page_no) is not int or page_no < 1:
        raise ValueError("page_no must be a positive integer")

    area_sqft = page_no * 10
    try:
        dynamodb.put_item(
            TableName=os.environ["RESULTS_TABLE_NAME"],
            Item={
                "job_id": {"S": job_id},
                "page_no": {"N": str(page_no)},
                "area_sqft": {"N": str(area_sqft)},
            },
            ConditionExpression="attribute_not_exists(job_id)",
        )
    except dynamodb.exceptions.ConditionalCheckFailedException:
        pass

    return {"job_id": job_id, "page_no": page_no, "area_sqft": area_sqft}

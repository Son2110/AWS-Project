"""Create an office and assign its manager (Admin only) with compensating rollback."""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

_LAMBDA_ROOT = str(Path(__file__).resolve().parents[1])
if _LAMBDA_ROOT not in sys.path:
    sys.path.insert(0, _LAMBDA_ROOT)

from common.auth import authorize_request  # noqa: E402
from common.logger import log_event  # noqa: E402
from common.response import json_response, options_response  # noqa: E402


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    if event.get("httpMethod") == "OPTIONS":
        return options_response(event, methods="POST,OPTIONS")

    try:
        body = json.loads(event.get("body") or "{}")
        org_alias = body.get("orgAlias")
        office_name = body.get("officeName")
        address = body.get("address", "")
        manager_email = body.get("managerEmail")
        manager_name = body.get("managerName") or manager_email

        ok, status, msg, _claims = authorize_request(event, {"Admin"}, org_alias)
        if not ok:
            return json_response(status, {"message": msg}, event, methods="POST,OPTIONS")

        if not all([org_alias, office_name, manager_email]):
            return json_response(400, {"message": "Missing required fields"}, event, methods="POST,OPTIONS")

        region = os.environ.get("AWS_REGION", "ap-southeast-1")
        user_pool_id = os.environ.get("USER_POOL_ID")
        dynamodb = boto3.resource("dynamodb", region_name=region)
        office_table = dynamodb.Table(os.environ["OFFICE_TABLE"])
        manager_table = dynamodb.Table(os.environ["MANAGER_TABLE"])
        cognito = boto3.client("cognito-idp", region_name=region)

        existing_offices = office_table.query(
            KeyConditionExpression=Key("orgAlias").eq(org_alias) & Key("entityId").begins_with("OFFICE#"),
            FilterExpression="#name = :officeName",
            ExpressionAttributeNames={"#name": "name"},
            ExpressionAttributeValues={":officeName": office_name},
        ).get("Items", [])
        if existing_offices:
            return json_response(
                409,
                {
                    "message": f'Office name "{office_name}" already exists in this organization',
                    "error": "OFFICE_NAME_ALREADY_EXISTS",
                    "existingOfficeId": existing_offices[0].get("officeId"),
                },
                event,
                methods="POST,OPTIONS",
            )

        existing_managers = manager_table.query(
            KeyConditionExpression=Key("orgAlias").eq(org_alias),
            FilterExpression="managerEmail = :email",
            ExpressionAttributeValues={":email": manager_email},
        ).get("Items", [])
        if existing_managers:
            return json_response(
                409,
                {
                    "message": f"Manager email {manager_email} is already assigned to an office",
                    "error": "MANAGER_ALREADY_ASSIGNED",
                },
                event,
                methods="POST,OPTIONS",
            )

        office_id = str(uuid.uuid4())
        manager_id = str(uuid.uuid4())
        timestamp = int(time.time())
        created_cognito_user = False

        if user_pool_id:
            try:
                cognito.admin_get_user(UserPoolId=user_pool_id, Username=manager_email)
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") != "UserNotFoundException":
                    raise
                cognito.admin_create_user(
                    UserPoolId=user_pool_id,
                    Username=manager_email,
                    UserAttributes=[
                        {"Name": "email", "Value": manager_email},
                        {"Name": "name", "Value": manager_name},
                        {"Name": "email_verified", "Value": "true"},
                        {"Name": "custom:orgAlias", "Value": org_alias},
                    ],
                    DesiredDeliveryMediums=["EMAIL"],
                )
                created_cognito_user = True

            try:
                cognito.admin_add_user_to_group(
                    UserPoolId=user_pool_id,
                    Username=manager_email,
                    GroupName="Manager",
                )
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") == "ResourceNotFoundException":
                    cognito.create_group(
                        UserPoolId=user_pool_id,
                        GroupName="Manager",
                        Description="Manager role for office management",
                        Precedence=1,
                    )
                    cognito.admin_add_user_to_group(
                        UserPoolId=user_pool_id,
                        Username=manager_email,
                        GroupName="Manager",
                    )

        try:
            office_table.put_item(
                Item={
                    "orgAlias": org_alias,
                    "entityId": f"OFFICE#{office_id}",
                    "officeId": office_id,
                    "name": office_name,
                    "address": address,
                    "createdAt": timestamp,
                }
            )
            manager_table.put_item(
                Item={
                    "orgAlias": org_alias,
                    "userId": manager_id,
                    "managerEmail": manager_email,
                    "name": manager_name,
                    "role": "MANAGER",
                    "assignedOfficeId": office_id,
                    "createdAt": timestamp,
                    "status": "ACTIVE",
                }
            )
        except Exception:
            # Roll back partial writes so Cognito and DynamoDB stay consistent.
            try:
                office_table.delete_item(Key={"orgAlias": org_alias, "entityId": f"OFFICE#{office_id}"})
            except Exception:
                pass
            if created_cognito_user and user_pool_id:
                try:
                    cognito.admin_delete_user(UserPoolId=user_pool_id, Username=manager_email)
                except Exception:
                    pass
            raise

        log_event("INFO", "Created office and manager", orgAlias=org_alias, officeId=office_id)
        return json_response(
            200,
            {"message": "Office and Manager created successfully", "officeId": office_id},
            event,
            methods="POST,OPTIONS",
        )
    except Exception as exc:
        log_event("ERROR", "CreateOfficeAndManager failed", error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="POST,OPTIONS")

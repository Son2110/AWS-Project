"""Organization admin signup with pending org reservation and custom:orgAlias."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import boto3
from botocore.exceptions import ClientError

_LAMBDA_ROOT = str(Path(__file__).resolve().parents[1])
if _LAMBDA_ROOT not in sys.path:
    sys.path.insert(0, _LAMBDA_ROOT)

from common.logger import log_event  # noqa: E402
from common.response import json_response, options_response  # noqa: E402


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    if event.get("httpMethod") == "OPTIONS":
        return options_response(event, methods="POST,OPTIONS")

    try:
        body = json.loads(event.get("body") or "{}")
        email = (body.get("email") or "").strip().lower()
        password = body.get("password") or ""
        company_name = (body.get("companyName") or "").strip()

        if not email or not password or not company_name:
            return json_response(
                400,
                {"message": "Missing required fields: email, password, companyName"},
                event,
                methods="POST,OPTIONS",
            )

        admin_name = email.split("@")[0]
        region = os.environ.get("AWS_REGION", "ap-southeast-1")
        client_id = os.environ.get("USER_POOL_CLIENT_ID") or os.environ["CLIENT_ID"]
        office_table_name = os.environ.get("OFFICE_TABLE") or os.environ["TABLE_NAME"]

        dynamodb = boto3.resource("dynamodb", region_name=region)
        office_table = dynamodb.Table(office_table_name)
        cognito = boto3.client("cognito-idp", region_name=region)

        # Atomically reserve the orgAlias as unverified before Cognito sign_up to prevent takeover.
        try:
            office_table.put_item(
                Item={
                    "orgAlias": company_name,
                    "entityId": "organization",
                    "adminEmail": email,
                    "adminName": admin_name,
                    "verified": False,
                    "createdAt": str(int(time.time())),
                },
                ConditionExpression="attribute_not_exists(orgAlias) AND attribute_not_exists(entityId)",
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                return json_response(409, {"message": "Organization name already exists"}, event, methods="POST,OPTIONS")
            raise

        try:
            signup_resp = cognito.sign_up(
                ClientId=client_id,
                Username=email,
                Password=password,
                UserAttributes=[
                    {"Name": "email", "Value": email},
                    {"Name": "name", "Value": admin_name},
                    {"Name": "custom:orgAlias", "Value": company_name},
                ],
                ClientMetadata={"companyName": company_name, "adminName": admin_name},
            )
            user_sub = signup_resp["UserSub"]
            office_table.update_item(
                Key={"orgAlias": company_name, "entityId": "organization"},
                UpdateExpression="SET userSub = :sub",
                ExpressionAttributeValues={":sub": user_sub},
            )
        except ClientError as exc:
            # Release pending reservation if Cognito signup failed.
            try:
                office_table.delete_item(Key={"orgAlias": company_name, "entityId": "organization"})
            except Exception:
                pass
            code = exc.response.get("Error", {}).get("Code")
            if code == "UsernameExistsException":
                return json_response(400, {"message": "User already exists"}, event, methods="POST,OPTIONS")
            if code == "InvalidPasswordException":
                return json_response(400, {"message": "Password does not meet requirements"}, event, methods="POST,OPTIONS")
            raise

        log_event("INFO", "Organization signup initiated", orgAlias=company_name)
        return json_response(
            200,
            {
                "message": "Signup successful. Please check your email for verification code.",
                "userSub": user_sub,
                "email": email,
            },
            event,
            methods="POST,OPTIONS",
        )
    except json.JSONDecodeError:
        return json_response(400, {"message": "Invalid JSON in request body"}, event, methods="POST,OPTIONS")
    except Exception as exc:
        log_event("ERROR", "Signup failed", error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="POST,OPTIONS")

"""Verify organization admin signup without allowing org takeover or group escalation."""

from __future__ import annotations

import json
import os
import sys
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
        code = (body.get("code") or "").strip()
        company_name = (body.get("companyName") or "").strip()

        if not email or not code or not company_name:
            return json_response(
                400,
                {"message": "Missing required fields: email, code, companyName"},
                event,
                methods="POST,OPTIONS",
            )

        region = os.environ.get("AWS_REGION", "ap-southeast-1")
        client_id = os.environ.get("USER_POOL_CLIENT_ID") or os.environ["CLIENT_ID"]
        user_pool_id = os.environ["USER_POOL_ID"]
        office_table_name = os.environ.get("OFFICE_TABLE") or os.environ["TABLE_NAME"]

        dynamodb = boto3.resource("dynamodb", region_name=region)
        office_table = dynamodb.Table(office_table_name)
        cognito = boto3.client("cognito-idp", region_name=region)

        # Verify a pending org reservation belongs strictly to this email before promoting to Admin.
        org_item = office_table.get_item(
            Key={"orgAlias": company_name, "entityId": "organization"}
        ).get("Item")
        if not org_item:
            return json_response(404, {"message": "Pending organization signup not found"}, event, methods="POST,OPTIONS")
        if org_item.get("verified") is True:
            return json_response(409, {"message": "Organization is already verified"}, event, methods="POST,OPTIONS")
        if org_item.get("adminEmail", "").lower() != email:
            return json_response(403, {"message": "Forbidden: email does not match pending organization"}, event, methods="POST,OPTIONS")

        try:
            cognito.confirm_sign_up(ClientId=client_id, Username=email, ConfirmationCode=code)
        except ClientError as exc:
            err_code = exc.response.get("Error", {}).get("Code")
            if err_code == "CodeMismatchException":
                return json_response(400, {"message": "Invalid verification code"}, event, methods="POST,OPTIONS")
            if err_code == "ExpiredCodeException":
                return json_response(400, {"message": "Verification code has expired"}, event, methods="POST,OPTIONS")
            if err_code == "NotAuthorizedException":
                return json_response(400, {"message": "User is already confirmed or not authorized"}, event, methods="POST,OPTIONS")
            raise

        user_info = cognito.admin_get_user(UserPoolId=user_pool_id, Username=email)
        user_attrs = {attr["Name"]: attr["Value"] for attr in user_info.get("UserAttributes", [])}
        user_sub = user_attrs.get("sub")

        if user_attrs.get("custom:orgAlias") != company_name:
            cognito.admin_update_user_attributes(
                UserPoolId=user_pool_id,
                Username=email,
                UserAttributes=[{"Name": "custom:orgAlias", "Value": company_name}],
            )

        try:
            cognito.admin_add_user_to_group(UserPoolId=user_pool_id, Username=email, GroupName="Admin")
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ResourceNotFoundException":
                cognito.create_group(
                    GroupName="Admin",
                    UserPoolId=user_pool_id,
                    Description="Administrator group with full access",
                    Precedence=1,
                )
                cognito.admin_add_user_to_group(UserPoolId=user_pool_id, Username=email, GroupName="Admin")
            else:
                raise

        office_table.update_item(
            Key={"orgAlias": company_name, "entityId": "organization"},
            UpdateExpression="SET verified = :v, userSub = :sub",
            ConditionExpression="adminEmail = :email AND (attribute_not_exists(verified) OR verified = :false)",
            ExpressionAttributeValues={
                ":v": True,
                ":sub": user_sub,
                ":email": email,
                ":false": False,
            },
        )

        log_event("INFO", "Verified organization admin signup", orgAlias=company_name)
        return json_response(
            200,
            {"message": "Email verified successfully. You can now login."},
            event,
            methods="POST,OPTIONS",
        )
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return json_response(409, {"message": "Organization already verified or email mismatch"}, event, methods="POST,OPTIONS")
        log_event("ERROR", "VerifySignup failed", error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="POST,OPTIONS")
    except json.JSONDecodeError:
        return json_response(400, {"message": "Invalid JSON in request body"}, event, methods="POST,OPTIONS")
    except Exception as exc:
        log_event("ERROR", "VerifySignup failed", error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="POST,OPTIONS")

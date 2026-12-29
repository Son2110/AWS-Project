"""Authenticate Admin or Manager via Cognito USER_PASSWORD_AUTH and verify org role."""

from __future__ import annotations

import base64
import json
import os
import sys
from pathlib import Path
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

_LAMBDA_ROOT = str(Path(__file__).resolve().parents[1])
if _LAMBDA_ROOT not in sys.path:
    sys.path.insert(0, _LAMBDA_ROOT)

from common.logger import log_event  # noqa: E402
from common.response import json_response, options_response  # noqa: E402


def _decode_jwt_groups(token: str) -> list[str]:
    try:
        parts = token.split(".")
        if len(parts) < 2:
            return []
        payload = parts[1]
        padding = (4 - len(payload) % 4) % 4
        decoded = json.loads(base64.urlsafe_b64decode(payload + "=" * padding))
        groups = decoded.get("cognito:groups", [])
        return list(groups) if isinstance(groups, list) else []
    except Exception:
        return []


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    if event.get("httpMethod") == "OPTIONS":
        return options_response(event, methods="POST,OPTIONS")

    try:
        body = json.loads(event["body"]) if "body" in event and event["body"] is not None else event
        username = (body.get("username") or "").strip()
        password = body.get("password") or ""
        company_name = (body.get("companyName") or "").strip()

        if not username or not password:
            return json_response(400, {"message": "Username and password are required"}, event, methods="POST,OPTIONS")
        if not company_name:
            return json_response(400, {"message": "Company name is required"}, event, methods="POST,OPTIONS")

        region = os.environ.get("AWS_REGION", "ap-southeast-1")
        client_id = os.environ.get("USER_POOL_CLIENT_ID") or os.environ["COGNITO_CLIENT_ID"]
        office_table_name = os.environ.get("OFFICE_TABLE") or os.environ["OFFICE_TABLE_NAME"]
        manager_table_name = os.environ.get("MANAGER_TABLE") or os.environ["MANAGER_TABLE_NAME"]

        cognito = boto3.client("cognito-idp", region_name=region)
        dynamodb = boto3.resource("dynamodb", region_name=region)
        office_table = dynamodb.Table(office_table_name)
        manager_table = dynamodb.Table(manager_table_name)

        response = cognito.initiate_auth(
            ClientId=client_id,
            AuthFlow="USER_PASSWORD_AUTH",
            AuthParameters={"USERNAME": username, "PASSWORD": password},
        )
        auth_result = response.get("AuthenticationResult", {})

        if "AccessToken" not in auth_result:
            challenge = response.get("ChallengeName", "UNKNOWN_CHALLENGE")
            if challenge == "NEW_PASSWORD_REQUIRED":
                return json_response(
                    200,
                    {
                        "challengeName": challenge,
                        "session": response.get("Session", ""),
                        "username": username,
                        "message": "New password required. Please change your password.",
                    },
                    event,
                    methods="POST,OPTIONS",
                )
            return json_response(403, {"message": f"Login failed: {challenge}"}, event, methods="POST,OPTIONS")

        access_token = auth_result["AccessToken"]
        id_token = auth_result.get("IdToken")
        refresh_token = auth_result.get("RefreshToken")

        user_info = cognito.get_user(AccessToken=access_token)
        attrs = {attr["Name"]: attr["Value"] for attr in user_info.get("UserAttributes", [])}
        user_id = attrs.get("sub")
        email = attrs.get("email", username)
        name = attrs.get("name", email.split("@")[0])

        cognito_groups = _decode_jwt_groups(access_token)
        is_in_admin_group = "Admin" in cognito_groups
        is_in_manager_group = "Manager" in cognito_groups

        role = None
        is_admin = False
        admin_org_alias = ""
        is_manager = False
        manager_office_id = ""

        if is_in_admin_group:
            office_data = office_table.get_item(
                Key={"orgAlias": company_name, "entityId": "organization"}
            ).get("Item")
            if office_data and office_data.get("verified", True) and office_data.get("adminEmail", "").lower() == email.lower():
                is_admin = True
                role = "admin"
                admin_org_alias = company_name

        if is_in_manager_group:
            managers = manager_table.query(
                KeyConditionExpression=Key("orgAlias").eq(company_name)
            ).get("Items", [])
            matching = [m for m in managers if m.get("managerEmail", "").lower() == email.lower()]
            if matching:
                is_manager = True
                manager_office_id = matching[0].get("assignedOfficeId", "")
                if not is_admin:
                    role = "manager"

        if not role:
            if is_in_admin_group:
                return json_response(403, {"message": "Access denied. Admin account not found in organization."}, event, methods="POST,OPTIONS")
            if is_in_manager_group:
                return json_response(403, {"message": "Access denied. Manager account not assigned to any office."}, event, methods="POST,OPTIONS")
            return json_response(403, {"message": "Access denied. Your account is not registered in the system."}, event, methods="POST,OPTIONS")

        has_office = True if is_admin else (is_manager and bool(manager_office_id))
        office_identifier = manager_office_id or admin_org_alias

        log_event("INFO", "User logged in", orgAlias=company_name, role=role)
        return json_response(
            200,
            {
                "message": "Login successful",
                "access_token": access_token,
                "refresh_token": refresh_token,
                "id_token": id_token,
                "user": {
                    "userId": user_id,
                    "email": email,
                    "name": name,
                    "role": role,
                    "orgAlias": company_name,
                    "officeId": office_identifier,
                    "hasOffice": has_office,
                    "cognitoGroups": cognito_groups,
                },
            },
            event,
            methods="POST,OPTIONS",
        )
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code == "NotAuthorizedException":
            return json_response(401, {"message": "Invalid username or password"}, event, methods="POST,OPTIONS")
        if code == "UserNotFoundException":
            return json_response(404, {"message": "User not found"}, event, methods="POST,OPTIONS")
        if code == "UserNotConfirmedException":
            return json_response(403, {"message": "User is not confirmed"}, event, methods="POST,OPTIONS")
        log_event("ERROR", "Login Cognito error", code=code, error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="POST,OPTIONS")
    except json.JSONDecodeError:
        return json_response(400, {"message": "Invalid JSON in request body"}, event, methods="POST,OPTIONS")
    except Exception as exc:
        log_event("ERROR", "Login failed", error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="POST,OPTIONS")

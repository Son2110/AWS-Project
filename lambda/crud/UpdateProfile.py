"""Update the authenticated user's profile in Cognito and OfficeTable."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import boto3

_LAMBDA_ROOT = str(Path(__file__).resolve().parents[1])
if _LAMBDA_ROOT not in sys.path:
    sys.path.insert(0, _LAMBDA_ROOT)

from common.auth import authorize_request  # noqa: E402
from common.logger import log_event  # noqa: E402
from common.response import json_response, options_response  # noqa: E402

ALLOWED_PROFILE_FIELDS = frozenset({"name", "phone", "avatar"})


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    if event.get("httpMethod") == "OPTIONS":
        return options_response(event, methods="PUT,POST,OPTIONS")

    try:
        body = json.loads(event["body"]) if "body" in event and isinstance(event["body"], str) else event
        org_alias = body.get("orgAlias")
        email = body.get("email")
        updates = body.get("updates") or {}

        ok, status, msg, claims = authorize_request(event, {"Admin", "Manager"}, org_alias)
        if not ok:
            return json_response(status, {"error": msg}, event, methods="PUT,POST,OPTIONS")

        if not org_alias or not email or not updates:
            return json_response(
                400,
                {"error": "Missing orgAlias, email, or updates"},
                event,
                methods="PUT,POST,OPTIONS",
            )

        # Fail closed: require matching email claim so users can only edit their own profile.
        token_email = claims.get("email")
        if not token_email or token_email.lower() != email.lower():
            return json_response(403, {"error": "Forbidden: cannot edit another user profile"}, event, methods="PUT,POST,OPTIONS")

        filtered = {k: v for k, v in updates.items() if k in ALLOWED_PROFILE_FIELDS}
        if not filtered:
            return json_response(400, {"error": "No valid fields to update"}, event, methods="PUT,POST,OPTIONS")

        region = os.environ.get("AWS_REGION", "ap-southeast-1")
        user_pool_id = os.environ.get("USER_POOL_ID")
        if user_pool_id:
            cognito_attrs = []
            if "name" in filtered:
                cognito_attrs.append({"Name": "name", "Value": str(filtered["name"])})
            if cognito_attrs:
                cognito = boto3.client("cognito-idp", region_name=region)
                cognito.admin_update_user_attributes(
                    UserPoolId=user_pool_id,
                    Username=email,
                    UserAttributes=cognito_attrs,
                )

        update_expr = "SET " + ", ".join(f"#{k} = :{k}" for k in filtered)
        expr_names = {f"#{k}": k for k in filtered}
        expr_values = {f":{k}": v for k, v in filtered.items()}

        dynamodb = boto3.resource("dynamodb", region_name=region)
        table = dynamodb.Table(os.environ["OFFICE_TABLE"])
        resp = table.update_item(
            Key={"orgAlias": org_alias, "entityId": f"USER#{email}"},
            UpdateExpression=update_expr,
            ExpressionAttributeNames=expr_names,
            ExpressionAttributeValues=expr_values,
            ReturnValues="UPDATED_NEW",
        )
        log_event("INFO", "Updated user profile", orgAlias=org_alias, fields=list(filtered.keys()))
        return json_response(
            200,
            {
                "message": "Profile updated successfully",
                "updatedAttributes": resp.get("Attributes", {}),
            },
            event,
            methods="PUT,POST,OPTIONS",
        )
    except Exception as exc:
        log_event("ERROR", "UpdateProfile failed", error=str(exc))
        return json_response(500, {"error": "Internal server error"}, event, methods="PUT,POST,OPTIONS")

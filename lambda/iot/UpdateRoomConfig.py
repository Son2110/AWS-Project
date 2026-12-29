"""Validate and update whitelisted Smart Office room configuration fields."""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import boto3
from botocore.exceptions import ClientError

_LAMBDA_ROOT = str(Path(__file__).resolve().parents[1])
if _LAMBDA_ROOT not in sys.path:
    sys.path.insert(0, _LAMBDA_ROOT)

from common.auth import authorize_request, get_org_alias  # noqa: E402
from common.logger import log_event  # noqa: E402
from common.response import json_response, options_response  # noqa: E402
from common.validation import validate_room_config_updates  # noqa: E402


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    if event.get("httpMethod") == "OPTIONS":
        return options_response(event, methods="POST,OPTIONS")

    try:
        body = json.loads(event["body"]) if "body" in event and isinstance(event["body"], str) else event
        office_id = body.get("officeId")
        room_id = body.get("roomId")
        org_alias = body.get("orgAlias")
        updates = body.get("updates")

        ok, status, msg, claims = authorize_request(event, {"Admin", "Manager"}, org_alias)
        if not ok:
            return json_response(status, {"error": msg}, event, methods="POST,OPTIONS")

        token_org = get_org_alias(claims)

        if not office_id or not room_id or not updates:
            return json_response(
                400,
                {"error": "Missing officeId, roomId, or updates"},
                event,
                methods="POST,OPTIONS",
            )

        validated, errors = validate_room_config_updates(updates)
        if errors:
            return json_response(400, {"error": "; ".join(errors)}, event, methods="POST,OPTIONS")

        update_parts = []
        expr_names: dict[str, str] = {}
        expr_values: dict[str, Any] = {}
        for key, value in validated.items():
            update_parts.append(f"#{key} = :{key}")
            expr_names[f"#{key}"] = key
            expr_values[f":{key}"] = value

        now_iso = datetime.now(timezone.utc).isoformat()
        update_parts.append("#lastUpdate = :lastUpdate")
        expr_names["#lastUpdate"] = "lastUpdate"
        expr_values[":lastUpdate"] = now_iso
        expr_values[":orgAlias"] = token_org

        dynamodb = boto3.resource("dynamodb", region_name=os.environ.get("AWS_REGION", "ap-southeast-1"))
        table = dynamodb.Table(os.environ["ROOM_CONFIG_TABLE"])

        resp = table.update_item(
            Key={"roomId": room_id, "officeId": office_id},
            UpdateExpression="SET " + ", ".join(update_parts),
            ExpressionAttributeNames=expr_names,
            ExpressionAttributeValues=expr_values,
            ConditionExpression="attribute_exists(roomId) AND attribute_exists(officeId) AND orgAlias = :orgAlias",
            ReturnValues="UPDATED_NEW",
        )
        log_event("INFO", "Updated room config", roomId=room_id, officeId=office_id, fields=list(validated.keys()))
        return json_response(
            200,
            {
                "message": "Room config updated successfully",
                "updatedAttributes": resp.get("Attributes", {}),
            },
            event,
            methods="POST,OPTIONS",
        )
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
            return json_response(
                404,
                {"error": "No room found with given officeId and roomId"},
                event,
                methods="POST,OPTIONS",
            )
        log_event("ERROR", "UpdateRoomConfig DynamoDB error", error=str(exc))
        return json_response(500, {"error": "Internal server error"}, event, methods="POST,OPTIONS")
    except Exception as exc:
        log_event("ERROR", "UpdateRoomConfig failed", error=str(exc))
        return json_response(500, {"error": "Internal server error"}, event, methods="POST,OPTIONS")

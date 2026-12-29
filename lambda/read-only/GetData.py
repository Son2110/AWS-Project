"""Query recent sensor telemetry logs for a room with bounded limit."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import boto3
from boto3.dynamodb.conditions import Attr, Key

_LAMBDA_ROOT = str(Path(__file__).resolve().parents[1])
if _LAMBDA_ROOT not in sys.path:
    sys.path.insert(0, _LAMBDA_ROOT)

from common.auth import authorize_request, get_org_alias  # noqa: E402
from common.logger import log_event  # noqa: E402
from common.response import json_response, options_response  # noqa: E402

DEFAULT_LIMIT = 50
MAX_LIMIT = 500


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    if event.get("httpMethod") == "OPTIONS":
        return options_response(event, methods="GET,OPTIONS")

    try:
        params = event.get("queryStringParameters") or {}
        room_id = params.get("roomId")
        org_alias = params.get("orgAlias")

        ok, status, msg, claims = authorize_request(event, {"Admin", "Manager"}, org_alias)
        if not ok:
            return json_response(status, {"message": msg}, event, methods="GET,OPTIONS")

        token_org = get_org_alias(claims)
        if not room_id:
            return json_response(400, {"message": "Missing required parameter: roomId"}, event, methods="GET,OPTIONS")

        try:
            limit = int(params.get("limit", DEFAULT_LIMIT))
        except (ValueError, TypeError):
            return json_response(400, {"message": "limit must be an integer"}, event, methods="GET,OPTIONS")

        limit = max(1, min(limit, MAX_LIMIT))

        region = os.environ.get("AWS_REGION", "ap-southeast-1")
        dynamodb = boto3.resource("dynamodb", region_name=region)

        # Verify room ownership against caller's tenant and capture verified officeId to prevent cross-tenant log mixing.
        config_table = dynamodb.Table(os.environ["ROOM_CONFIG_TABLE"])
        office_id = params.get("officeId")
        verified_office_id = None
        if office_id:
            room_item = config_table.get_item(Key={"roomId": room_id, "officeId": office_id}).get("Item")
            if not room_item or room_item.get("orgAlias") != token_org:
                return json_response(403, {"message": "Forbidden: cross-tenant access denied"}, event, methods="GET,OPTIONS")
            verified_office_id = room_item["officeId"]
        else:
            matches = config_table.query(KeyConditionExpression=Key("roomId").eq(room_id)).get("Items", [])
            tenant_match = next((m for m in matches if m.get("orgAlias") == token_org), None)
            if not tenant_match:
                return json_response(403, {"message": "Forbidden: cross-tenant access denied"}, event, methods="GET,OPTIONS")
            verified_office_id = tenant_match["officeId"]

        table_name = os.environ.get("ROOM_LOG_TABLE") or os.environ["SENSOR_LOG_TABLE"]
        table = dynamodb.Table(table_name)

        resp = table.query(
            KeyConditionExpression=Key("roomId").eq(room_id),
            FilterExpression=Attr("officeId").eq(verified_office_id),
            ScanIndexForward=False,
            Limit=limit,
        )
        items = resp.get("Items", [])
        items.reverse()

        return json_response(
            200,
            {
                "roomId": room_id,
                "data_count": len(items),
                "data": items,
            },
            event,
            methods="GET,OPTIONS",
        )
    except Exception as exc:
        log_event("ERROR", "GetData failed", error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="GET,OPTIONS")

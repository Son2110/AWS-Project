"""Get a single room configuration merged with AWS IoT Device Shadow status."""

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

from common.auth import authorize_request, get_org_alias  # noqa: E402
from common.logger import log_event  # noqa: E402
from common.response import json_response, options_response  # noqa: E402


def _get_device_status(iot_data: Any, thing_name: str) -> dict[str, str]:
    try:
        resp = iot_data.get_thing_shadow(thingName=thing_name)
        payload = json.loads(resp["payload"].read())
        reported = payload.get("state", {}).get("reported", {})
        return {
            "deviceStatus": reported.get("deviceStatus", "OFF"),
            "connectionStatus": reported.get("connectionStatus", "OFFLINE"),
        }
    except Exception as exc:
        log_event("WARN", "Shadow lookup fallback to OFFLINE", thingName=thing_name, error=str(exc))
        return {"deviceStatus": "OFF", "connectionStatus": "OFFLINE"}


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    if event.get("httpMethod") == "OPTIONS":
        return options_response(event, methods="GET,OPTIONS")

    try:
        params = event.get("queryStringParameters") or {}
        path_params = event.get("pathParameters") or {}
        office_id = params.get("officeId") or path_params.get("officeId")
        room_id = params.get("roomId") or path_params.get("roomId")
        org_alias = params.get("orgAlias")

        if (not office_id or not room_id) and event.get("body"):
            body = json.loads(event["body"])
            office_id = office_id or body.get("officeId")
            room_id = room_id or body.get("roomId")
            org_alias = org_alias or body.get("orgAlias")

        ok, status, msg, claims = authorize_request(event, {"Admin", "Manager"}, org_alias)
        if not ok:
            return json_response(status, {"error": msg}, event, methods="GET,OPTIONS")

        token_org = get_org_alias(claims)

        if not office_id or not room_id:
            return json_response(
                400,
                {"error": "Missing required parameters: officeId and roomId"},
                event,
                methods="GET,OPTIONS",
            )

        region = os.environ.get("AWS_REGION", "ap-southeast-1")
        dynamodb = boto3.resource("dynamodb", region_name=region)
        table = dynamodb.Table(os.environ["ROOM_CONFIG_TABLE"])

        resp = table.get_item(Key={"roomId": room_id, "officeId": office_id})
        if "Item" not in resp:
            return json_response(404, {"error": "Room configuration not found"}, event, methods="GET,OPTIONS")

        room_config = resp["Item"]
        if room_config.get("orgAlias") != token_org:
            return json_response(403, {"error": "Forbidden: cross-tenant access denied"}, event, methods="GET,OPTIONS")
        thing_name = room_config.get("thingName")
        if thing_name:
            iot_endpoint = os.environ.get("AWS_IOT_ENDPOINT", "")
            iot_kwargs: dict[str, Any] = {"region_name": region}
            if iot_endpoint and not iot_endpoint.startswith("<"):
                iot_kwargs["endpoint_url"] = (
                    iot_endpoint if iot_endpoint.startswith("http") else f"https://{iot_endpoint}"
                )
            iot_data = boto3.client("iot-data", **iot_kwargs)
            status_info = _get_device_status(iot_data, thing_name)
            room_config["deviceStatus"] = status_info["deviceStatus"]
            room_config["connectionStatus"] = status_info["connectionStatus"]

        return json_response(200, room_config, event, methods="GET,OPTIONS")
    except Exception as exc:
        log_event("ERROR", "GetRoomConfig failed", error=str(exc))
        return json_response(500, {"error": "Internal server error"}, event, methods="GET,OPTIONS")

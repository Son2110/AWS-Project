"""List rooms for an office via GSI officeId-roomId-index with IoT Shadow status."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key

_LAMBDA_ROOT = str(Path(__file__).resolve().parents[1])
if _LAMBDA_ROOT not in sys.path:
    sys.path.insert(0, _LAMBDA_ROOT)

from common.auth import authorize_request, get_org_alias  # noqa: E402
from common.logger import log_event  # noqa: E402
from common.response import json_response, options_response  # noqa: E402

GSI_NAME = "officeId-roomId-index"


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


def _query_rooms_by_office(table: Any, office_id: str) -> list[dict[str, Any]]:
    resp = table.query(
        IndexName=GSI_NAME,
        KeyConditionExpression=Key("officeId").eq(office_id),
    )
    return resp.get("Items", [])


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    if event.get("httpMethod") == "OPTIONS":
        return options_response(event, methods="GET,OPTIONS")

    try:
        params = event.get("queryStringParameters") or {}
        path_params = event.get("pathParameters") or {}
        office_id = params.get("officeId") or path_params.get("officeId")
        org_alias = params.get("orgAlias")

        ok, status, msg, claims = authorize_request(event, {"Admin", "Manager"}, org_alias)
        if not ok:
            return json_response(status, {"error": msg}, event, methods="GET,OPTIONS")

        token_org = get_org_alias(claims)
        if not office_id:
            return json_response(400, {"error": "Missing required parameter: officeId"}, event, methods="GET,OPTIONS")

        region = os.environ.get("AWS_REGION", "ap-southeast-1")
        iot_endpoint = os.environ.get("AWS_IOT_ENDPOINT", "")
        dynamodb = boto3.resource("dynamodb", region_name=region)

        # Verify office belongs to the caller's tenant before listing rooms.
        office_table_name = os.environ.get("OFFICE_TABLE", "OfficeTable")
        office = dynamodb.Table(office_table_name).get_item(
            Key={"orgAlias": token_org, "entityId": f"OFFICE#{office_id}"}
        ).get("Item")
        if not office:
            return json_response(403, {"error": "Forbidden: office does not belong to your organization"}, event, methods="GET,OPTIONS")

        table = dynamodb.Table(os.environ["ROOM_CONFIG_TABLE"])

        iot_kwargs: dict[str, Any] = {"region_name": region}
        if iot_endpoint and not iot_endpoint.startswith("<"):
            iot_kwargs["endpoint_url"] = (
                iot_endpoint if iot_endpoint.startswith("http") else f"https://{iot_endpoint}"
            )
        iot_data = boto3.client("iot-data", **iot_kwargs)

        rooms = _query_rooms_by_office(table, office_id)
        for room in rooms:
            thing_name = room.get("thingName")
            if thing_name:
                status_info = _get_device_status(iot_data, thing_name)
                room["deviceStatus"] = status_info["deviceStatus"]
                room["connectionStatus"] = status_info["connectionStatus"]

        return json_response(
            200,
            {
                "officeId": office_id,
                "roomCount": len(rooms),
                "rooms": rooms,
                "iotEndpoint": iot_endpoint,
            },
            event,
            methods="GET,OPTIONS",
        )
    except Exception as exc:
        log_event("ERROR", "ListRoom failed", error=str(exc))
        return json_response(500, {"error": "Internal server error"}, event, methods="GET,OPTIONS")

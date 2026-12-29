"""Get office details and assigned manager information (Admin only)."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key

_LAMBDA_ROOT = str(Path(__file__).resolve().parents[1])
if _LAMBDA_ROOT not in sys.path:
    sys.path.insert(0, _LAMBDA_ROOT)

from common.auth import authorize_request  # noqa: E402
from common.logger import log_event  # noqa: E402
from common.response import json_response, options_response  # noqa: E402


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    if event.get("httpMethod") == "OPTIONS":
        return options_response(event, methods="GET,OPTIONS")

    try:
        params = event.get("queryStringParameters") or {}
        org_alias = params.get("orgAlias", "").strip()
        office_id = params.get("officeId", "").strip()

        ok, status, msg, _claims = authorize_request(event, {"Admin"}, org_alias or None)
        if not ok:
            return json_response(status, {"message": msg}, event, methods="GET,OPTIONS")

        if not org_alias or not office_id:
            return json_response(
                400,
                {"message": "orgAlias and officeId are required"},
                event,
                methods="GET,OPTIONS",
            )

        dynamodb = boto3.resource("dynamodb", region_name=os.environ.get("AWS_REGION", "ap-southeast-1"))
        office_table = dynamodb.Table(os.environ["OFFICE_TABLE"])
        manager_table = dynamodb.Table(os.environ["MANAGER_TABLE"])

        entity_id = f"OFFICE#{office_id}"
        office = office_table.get_item(Key={"orgAlias": org_alias, "entityId": entity_id}).get("Item")
        if not office:
            return json_response(404, {"message": "Office not found"}, event, methods="GET,OPTIONS")

        managers = manager_table.query(
            KeyConditionExpression=Key("orgAlias").eq(org_alias),
            FilterExpression="assignedOfficeId = :officeId",
            ExpressionAttributeValues={":officeId": office_id},
        ).get("Items", [])

        manager_info = None
        if managers:
            manager = managers[0]
            manager_info = {
                "userId": manager.get("userId"),
                "managerName": manager.get("name", "N/A"),
                "managerEmail": manager.get("managerEmail", "N/A"),
                "managerRole": manager.get("role", "MANAGER"),
                "managerStatus": manager.get("status", "ACTIVE"),
                "assignedAt": manager.get("createdAt"),
            }

        office_detail = {
            "officeId": office.get("officeId"),
            "name": office.get("name"),
            "address": office.get("address"),
            "createdAt": office.get("createdAt"),
            "orgAlias": office.get("orgAlias"),
            "entityId": office.get("entityId"),
            "manager": manager_info,
        }
        return json_response(200, {"office": office_detail}, event, methods="GET,OPTIONS")
    except Exception as exc:
        log_event("ERROR", "GetOfficeDetail failed", error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="GET,OPTIONS")

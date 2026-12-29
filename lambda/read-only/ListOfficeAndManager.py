"""List offices with assigned manager info for an organization (Admin only)."""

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

        ok, status, msg, _claims = authorize_request(event, {"Admin"}, org_alias or None)
        if not ok:
            return json_response(status, {"message": msg}, event, methods="GET,OPTIONS")

        if not org_alias:
            return json_response(400, {"message": "orgAlias is required"}, event, methods="GET,OPTIONS")

        dynamodb = boto3.resource("dynamodb", region_name=os.environ.get("AWS_REGION", "ap-southeast-1"))
        office_table = dynamodb.Table(os.environ["OFFICE_TABLE"])
        manager_table = dynamodb.Table(os.environ["MANAGER_TABLE"])

        office_items = office_table.query(
            KeyConditionExpression=Key("orgAlias").eq(org_alias) & Key("entityId").begins_with("OFFICE#")
        ).get("Items", [])
        offices = [item for item in office_items if item.get("officeId")]

        managers = manager_table.query(
            KeyConditionExpression=Key("orgAlias").eq(org_alias)
        ).get("Items", [])

        manager_map: dict[str, dict[str, Any]] = {}
        for manager in managers:
            assigned_office_id = manager.get("assignedOfficeId")
            if assigned_office_id:
                manager_map[assigned_office_id] = {
                    "managerName": manager.get("name", "N/A"),
                    "managerEmail": manager.get("managerEmail", "N/A"),
                    "managerRole": manager.get("role", "MANAGER"),
                    "managerStatus": manager.get("status", "ACTIVE"),
                }

        offices_with_managers = [
            {
                "officeId": office.get("officeId"),
                "name": office.get("name"),
                "address": office.get("address"),
                "createdAt": office.get("createdAt"),
                "orgAlias": office.get("orgAlias"),
                "manager": manager_map.get(
                    office.get("officeId"),
                    {
                        "managerName": "N/A",
                        "managerEmail": "N/A",
                        "managerRole": "N/A",
                        "managerStatus": "N/A",
                    },
                ),
            }
            for office in offices
        ]

        return json_response(
            200,
            {"offices": offices_with_managers, "count": len(offices_with_managers)},
            event,
            methods="GET,OPTIONS",
        )
    except Exception as exc:
        log_event("ERROR", "ListOfficeAndManager failed", error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="GET,OPTIONS")

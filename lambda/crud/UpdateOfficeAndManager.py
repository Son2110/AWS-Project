"""Update Office or Manager metadata (Admin only)."""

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

OFFICE_ALLOWED_FIELDS = frozenset({"name", "address"})
MANAGER_ALLOWED_FIELDS = frozenset({"name", "status"})


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    if event.get("httpMethod") == "OPTIONS":
        return options_response(event, methods="PUT,OPTIONS")

    try:
        body = json.loads(event.get("body") or "{}")
        target = body.get("target")
        org_alias = body.get("orgAlias")
        updates = body.get("updates") or {}

        ok, status, msg, _claims = authorize_request(event, {"Admin"}, org_alias)
        if not ok:
            return json_response(status, {"message": msg}, event, methods="PUT,OPTIONS")

        if not target or not org_alias or not updates:
            return json_response(
                400,
                {"message": "Missing target, orgAlias or updates"},
                event,
                methods="PUT,OPTIONS",
            )

        if target not in {"OFFICE", "MANAGER"}:
            return json_response(
                400,
                {"message": "Invalid target. Must be OFFICE or MANAGER"},
                event,
                methods="PUT,OPTIONS",
            )

        allowed_fields = OFFICE_ALLOWED_FIELDS if target == "OFFICE" else MANAGER_ALLOWED_FIELDS
        filtered = {k: v for k, v in updates.items() if k in allowed_fields}
        if not filtered:
            return json_response(
                400,
                {"message": f"No valid fields to update. Allowed: {sorted(allowed_fields)}"},
                event,
                methods="PUT,OPTIONS",
            )

        update_expr = "SET " + ", ".join(f"#{k} = :{k}" for k in filtered)
        expr_names = {f"#{k}": k for k in filtered}
        expr_values = {f":{k}": v for k, v in filtered.items()}

        dynamodb = boto3.resource("dynamodb", region_name=os.environ.get("AWS_REGION", "ap-southeast-1"))

        if target == "OFFICE":
            office_id = body.get("officeId")
            if not office_id:
                return json_response(400, {"message": "Missing officeId for Office update"}, event, methods="PUT,OPTIONS")
            table = dynamodb.Table(os.environ["OFFICE_TABLE"])
            key = {"orgAlias": org_alias, "entityId": f"OFFICE#{office_id}"}
            if "Item" not in table.get_item(Key=key):
                return json_response(404, {"message": "Office not found"}, event, methods="PUT,OPTIONS")
            table.update_item(
                Key=key,
                UpdateExpression=update_expr,
                ExpressionAttributeNames=expr_names,
                ExpressionAttributeValues=expr_values,
            )
            message = f"Office {office_id} updated successfully"
        else:
            user_id = body.get("userId")
            if not user_id:
                return json_response(400, {"message": "Missing userId for Manager update"}, event, methods="PUT,OPTIONS")
            table = dynamodb.Table(os.environ["MANAGER_TABLE"])
            key = {"orgAlias": org_alias, "userId": user_id}
            if "Item" not in table.get_item(Key=key):
                return json_response(404, {"message": "Manager not found"}, event, methods="PUT,OPTIONS")
            table.update_item(
                Key=key,
                UpdateExpression=update_expr,
                ExpressionAttributeNames=expr_names,
                ExpressionAttributeValues=expr_values,
            )
            message = f"Manager {user_id} updated successfully"

        log_event("INFO", "Updated entity", target=target, orgAlias=org_alias, fields=list(filtered.keys()))
        return json_response(
            200,
            {"message": message, "updatedFields": list(filtered.keys())},
            event,
            methods="PUT,OPTIONS",
        )
    except Exception as exc:
        log_event("ERROR", "UpdateOfficeAndManager failed", error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="PUT,OPTIONS")

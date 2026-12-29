"""Delete an office (and its manager) or a manager record (Admin only)."""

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

from common.auth import authorize_request  # noqa: E402
from common.logger import log_event  # noqa: E402
from common.response import json_response, options_response  # noqa: E402


def _is_admin_user(cognito: Any, user_pool_id: str | None, email: str | None) -> bool:
    if not user_pool_id or not email:
        return True  # Fail closed to avoid accidentally deleting an Admin user.
    try:
        resp = cognito.admin_list_groups_for_user(UserPoolId=user_pool_id, Username=email)
        return any(g["GroupName"] == "Admin" for g in resp.get("Groups", []))
    except Exception as exc:
        log_event("WARN", "Failed checking Admin group; skipping user deletion", error=str(exc))
        return True


def _remove_cognito_manager(cognito: Any, user_pool_id: str | None, email: str | None) -> None:
    if not user_pool_id or not email:
        return
    try:
        cognito.admin_remove_user_from_group(UserPoolId=user_pool_id, Username=email, GroupName="Manager")
    except Exception as exc:
        log_event("WARN", "Failed removing user from Manager group", error=str(exc))
    if not _is_admin_user(cognito, user_pool_id, email):
        try:
            cognito.admin_delete_user(UserPoolId=user_pool_id, Username=email)
        except Exception as exc:
            log_event("WARN", "Failed deleting Cognito user", error=str(exc))


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    if event.get("httpMethod") == "OPTIONS":
        return options_response(event, methods="DELETE,OPTIONS")

    try:
        body = json.loads(event.get("body") or "{}")
        action = body.get("action")
        org_alias = body.get("orgAlias")

        ok, status, msg, _claims = authorize_request(event, {"Admin"}, org_alias)
        if not ok:
            return json_response(status, {"message": msg}, event, methods="DELETE,OPTIONS")

        if not action or not org_alias:
            return json_response(400, {"message": "Missing action or orgAlias"}, event, methods="DELETE,OPTIONS")

        region = os.environ.get("AWS_REGION", "ap-southeast-1")
        user_pool_id = os.environ.get("USER_POOL_ID")
        dynamodb = boto3.resource("dynamodb", region_name=region)
        office_table = dynamodb.Table(os.environ["OFFICE_TABLE"])
        manager_table = dynamodb.Table(os.environ["MANAGER_TABLE"])
        cognito = boto3.client("cognito-idp", region_name=region)

        if action == "DELETE_OFFICE":
            office_id = body.get("officeId")
            if not office_id:
                return json_response(400, {"message": "Missing officeId"}, event, methods="DELETE,OPTIONS")

            entity_id = f"OFFICE#{office_id}"
            office = office_table.get_item(Key={"orgAlias": org_alias, "entityId": entity_id}).get("Item")
            if not office:
                return json_response(404, {"message": "Office not found"}, event, methods="DELETE,OPTIONS")

            delete_manager = bool(body.get("deleteManager", True))
            if delete_manager:
                managers = manager_table.query(
                    KeyConditionExpression=Key("orgAlias").eq(org_alias),
                    FilterExpression="assignedOfficeId = :officeId",
                    ExpressionAttributeValues={":officeId": office_id},
                ).get("Items", [])
                for mgr in managers:
                    manager_table.delete_item(Key={"orgAlias": org_alias, "userId": mgr["userId"]})
                    _remove_cognito_manager(cognito, user_pool_id, mgr.get("managerEmail"))

            office_table.delete_item(Key={"orgAlias": org_alias, "entityId": entity_id})
            log_event("INFO", "Deleted office", orgAlias=org_alias, officeId=office_id)
            return json_response(
                200,
                {"message": "Office and manager deleted successfully"},
                event,
                methods="DELETE,OPTIONS",
            )

        if action == "DELETE_MANAGER":
            user_id = body.get("userId")
            if not user_id:
                return json_response(400, {"message": "Missing userId"}, event, methods="DELETE,OPTIONS")

            mgr = manager_table.get_item(Key={"orgAlias": org_alias, "userId": user_id}).get("Item")
            if not mgr:
                return json_response(404, {"message": "Manager not found"}, event, methods="DELETE,OPTIONS")

            manager_table.delete_item(Key={"orgAlias": org_alias, "userId": user_id})
            _remove_cognito_manager(cognito, user_pool_id, mgr.get("managerEmail"))
            log_event("INFO", "Deleted manager", orgAlias=org_alias, userId=user_id)
            return json_response(200, {"message": "Manager deleted successfully"}, event, methods="DELETE,OPTIONS")

        return json_response(
            400,
            {"message": "Invalid action. Must be DELETE_OFFICE or DELETE_MANAGER"},
            event,
            methods="DELETE,OPTIONS",
        )
    except Exception as exc:
        log_event("ERROR", "DeleteOfficeAndManager failed", error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="DELETE,OPTIONS")

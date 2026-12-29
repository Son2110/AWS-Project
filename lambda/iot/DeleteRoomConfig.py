"""Delete a room, clean up EventBridge schedules, and revoke its IoT Thing/certificate."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import boto3
from botocore.exceptions import ClientError

_LAMBDA_ROOT = str(Path(__file__).resolve().parents[1])
if _LAMBDA_ROOT not in sys.path:
    sys.path.insert(0, _LAMBDA_ROOT)

from automation.AutomationSetup import delete_schedule_rules  # noqa: E402
from common.auth import authorize_request, get_org_alias  # noqa: E402
from common.logger import log_event  # noqa: E402
from common.response import json_response, options_response  # noqa: E402


def _cleanup_iot_thing(iot_client: Any, thing_name: str) -> None:
    try:
        principals = iot_client.list_thing_principals(thingName=thing_name).get("principals", [])
        for principal_arn in principals:
            iot_client.detach_thing_principal(thingName=thing_name, principal=principal_arn)
            cert_id = principal_arn.split("/")[-1]
            try:
                policies = iot_client.list_attached_policies(target=principal_arn).get("policies", [])
            except Exception:
                policies = iot_client.list_principal_policies(principal=principal_arn).get("policies", [])
            for policy in policies:
                iot_client.detach_policy(policyName=policy["policyName"], target=principal_arn)
            iot_client.update_certificate(certificateId=cert_id, newStatus="INACTIVE")
            iot_client.delete_certificate(certificateId=cert_id)
        iot_client.delete_thing(thingName=thing_name)
        log_event("INFO", "Deleted IoT Thing and certificates", thingName=thing_name)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "ResourceNotFoundException":
            log_event("WARN", "IoT Thing already absent", thingName=thing_name)
        else:
            log_event("WARN", "IoT Thing cleanup warning", thingName=thing_name, error=str(exc))


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    if event.get("httpMethod") == "OPTIONS":
        return options_response(event, methods="DELETE,OPTIONS")

    try:
        body = json.loads(event.get("body") or "{}")
        office_id = body.get("officeId")
        room_id = body.get("roomId")
        org_alias = body.get("orgAlias")

        ok, status, msg, claims = authorize_request(event, {"Admin", "Manager"}, org_alias)
        if not ok:
            return json_response(status, {"message": msg}, event, methods="DELETE,OPTIONS")

        token_org = get_org_alias(claims)
        if not office_id or not room_id:
            return json_response(400, {"message": "Missing officeId or roomId"}, event, methods="DELETE,OPTIONS")

        region = os.environ.get("AWS_REGION", "ap-southeast-1")
        dynamodb = boto3.resource("dynamodb", region_name=region)
        table = dynamodb.Table(os.environ["ROOM_CONFIG_TABLE"])

        existing = table.get_item(Key={"roomId": room_id, "officeId": office_id}).get("Item")
        if not existing:
            return json_response(404, {"message": "Room not found"}, event, methods="DELETE,OPTIONS")
        if existing.get("orgAlias") != token_org:
            return json_response(403, {"message": "Forbidden: cross-tenant access denied"}, event, methods="DELETE,OPTIONS")

        # Never trust attacker-supplied thingName; always use the verified DB record.
        thing_name = existing.get("thingName")

        # 1. Remove EventBridge schedule rules for this room.
        events_client = boto3.client("events", region_name=region)
        removed_rules = delete_schedule_rules(events_client, room_id, office_id)

        # 2. Revoke IoT Thing, policies, and certificates in AWS-required order.
        if thing_name:
            iot_client = boto3.client("iot", region_name=region)
            _cleanup_iot_thing(iot_client, thing_name)

        # 3. Delete DynamoDB record.
        table.delete_item(Key={"roomId": room_id, "officeId": office_id})
        log_event("INFO", "Deleted room", roomId=room_id, officeId=office_id, removedRules=removed_rules)

        return json_response(
            200,
            {
                "message": "Room deleted successfully",
                "roomId": room_id,
                "officeId": office_id,
                "thingName": thing_name,
                "removedRules": removed_rules,
            },
            event,
            methods="DELETE,OPTIONS",
        )
    except Exception as exc:
        log_event("ERROR", "DeleteRoomConfig failed", error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="DELETE,OPTIONS")

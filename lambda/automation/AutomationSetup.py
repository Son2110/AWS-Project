"""EventBridge cron scheduler driven by RoomConfig DynamoDB Streams."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

import boto3
from boto3.dynamodb.types import TypeDeserializer
from botocore.exceptions import ClientError

_LAMBDA_ROOT = str(Path(__file__).resolve().parents[1])
if _LAMBDA_ROOT not in sys.path:
    sys.path.insert(0, _LAMBDA_ROOT)

from common.logger import log_event  # noqa: E402
from common.validation import validate_hhmm  # noqa: E402

deserializer = TypeDeserializer()


def _get_events_client():
    return boto3.client("events", region_name=os.environ.get("AWS_REGION", "ap-southeast-1"))


def _deserialize(image: dict[str, Any]) -> dict[str, Any]:
    return {k: deserializer.deserialize(v) for k, v in image.items()}


def rule_name_for(room_id: str, action: str, office_id: str = "") -> str:
    """Return collision-resistant EventBridge rule name matching Room_*_Auto_* (<= 64 chars)."""
    suffix = f"_Auto_{action}"
    scope = f"{office_id}:{room_id}" if office_id else room_id
    digest = hashlib.sha256(scope.encode("utf-8")).hexdigest()[:8]
    safe_room = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in room_id)
    max_prefix_len = 64 - len("Room_") - 1 - len(digest) - len(suffix)
    return f"Room_{safe_room[:max_prefix_len]}_{digest}{suffix}"


def hhmm_vn_to_utc_cron(hhmm: str) -> str:
    """Convert HH:MM in Asia/Ho_Chi_Minh (UTC+7) to EventBridge UTC cron."""
    if not validate_hhmm(hhmm):
        raise ValueError(f"Invalid HH:MM time: {hhmm}")
    hour_str, minute_str = hhmm.strip().split(":")
    utc_hour = (int(hour_str) - 7) % 24
    minute = int(minute_str)
    return f"cron({minute} {utc_hour} * * ? *)"


def delete_schedule_rules(events_client: Any, room_id: str, office_id: str = "") -> list[str]:
    """Detach targets and delete ON/OFF EventBridge rules for a room."""
    removed: list[str] = []
    for action in ("ON", "OFF"):
        name = rule_name_for(room_id, action, office_id)
        try:
            targets_resp = events_client.list_targets_by_rule(Rule=name)
            target_ids = [t["Id"] for t in targets_resp.get("Targets", [])]
            if target_ids:
                events_client.remove_targets(Rule=name, Ids=target_ids)
            events_client.delete_rule(Name=name)
            removed.append(name)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code != "ResourceNotFoundException":
                log_event("WARN", "Failed deleting EventBridge rule", rule=name, error=str(exc))
    return removed


def _upsert_rule(
    events_client: Any,
    room_id: str,
    office_id: str,
    action: str,
    hhmm_vn: str,
    target_arn: str,
) -> str:
    name = rule_name_for(room_id, action, office_id)
    cron_expr = hhmm_vn_to_utc_cron(hhmm_vn)
    events_client.put_rule(
        Name=name,
        ScheduleExpression=cron_expr,
        State="ENABLED",
        Description=f"Smart Office auto-{action} for room {room_id} ({hhmm_vn} UTC+7)",
    )
    payload = {
        "officeId": office_id,
        "roomId": room_id,
        "action": "SET_STATE",
        "state": action,
        "triggeredBy": "Schedule",
    }
    events_client.put_targets(
        Rule=name,
        Targets=[
            {
                "Id": f"{name}_target"[:64],
                "Arn": target_arn,
                "Input": json.dumps(payload),
            }
        ],
    )
    return cron_expr


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    events_client = _get_events_client()
    target_arn = os.environ.get("AUTOMATION_HANDLER_ARN", "")
    processed = 0
    updated_rules: list[str] = []
    deleted_rules: list[str] = []

    for record in event.get("Records", []):
        event_name = record.get("eventName")
        ddb = record.get("dynamodb", {})

        if event_name == "REMOVE":
            old_data = _deserialize(ddb.get("OldImage", {}))
            room_id = old_data.get("roomId")
            office_id = old_data.get("officeId", "")
            if room_id:
                deleted_rules.extend(delete_schedule_rules(events_client, room_id, office_id))
                processed += 1
            continue

        if event_name not in {"INSERT", "MODIFY"} or "NewImage" not in ddb:
            continue

        new_data = _deserialize(ddb["NewImage"])
        old_data = _deserialize(ddb.get("OldImage", {})) if "OldImage" in ddb else {}
        room_id = new_data.get("roomId")
        office_id = new_data.get("officeId")
        if not room_id or not office_id:
            continue

        # Skip unrelated updates (e.g. telemetry writes) to avoid unnecessary API calls.
        schedule_fields = ("autoControl", "autoOnTime", "autoOffTime")
        if event_name == "MODIFY" and all(new_data.get(f) == old_data.get(f) for f in schedule_fields):
            continue

        auto_control = str(new_data.get("autoControl", "OFF")).upper()
        if auto_control != "ON":
            deleted_rules.extend(delete_schedule_rules(events_client, room_id, office_id))
            processed += 1
            continue

        if not target_arn:
            log_event("WARN", "AUTOMATION_HANDLER_ARN not configured; skipping rule upsert", roomId=room_id)
            continue

        for action, field in (("ON", "autoOnTime"), ("OFF", "autoOffTime")):
            hhmm = new_data.get(field)
            if hhmm and validate_hhmm(hhmm):
                cron_expr = _upsert_rule(events_client, room_id, office_id, action, hhmm, target_arn)
                updated_rules.append(f"{rule_name_for(room_id, action, office_id)}:{cron_expr}")
                log_event("INFO", "Upserted automation rule", roomId=room_id, action=action, cron=cron_expr)
            else:
                # Remove stale rule if its time field was cleared.
                name = rule_name_for(room_id, action, office_id)
                try:
                    targets_resp = events_client.list_targets_by_rule(Rule=name)
                    target_ids = [t["Id"] for t in targets_resp.get("Targets", [])]
                    if target_ids:
                        events_client.remove_targets(Rule=name, Ids=target_ids)
                    events_client.delete_rule(Name=name)
                    deleted_rules.append(name)
                except ClientError as exc:
                    if exc.response.get("Error", {}).get("Code") != "ResourceNotFoundException":
                        log_event("WARN", "Failed removing cleared rule", rule=name, error=str(exc))

        processed += 1

    return {
        "statusCode": 200,
        "processed": processed,
        "updatedRules": updated_rules,
        "deletedRules": deleted_rules,
    }

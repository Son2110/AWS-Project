"""Publish scheduled ON/OFF commands from EventBridge to AWS IoT Core MQTT."""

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

from common.logger import log_event  # noqa: E402


def _get_iot_data_client():
    endpoint = os.environ.get("AWS_IOT_ENDPOINT")
    kwargs: dict[str, Any] = {"region_name": os.environ.get("AWS_REGION", "ap-southeast-1")}
    if endpoint and not endpoint.startswith("<"):
        kwargs["endpoint_url"] = endpoint if endpoint.startswith("http") else f"https://{endpoint}"
    return boto3.client("iot-data", **kwargs)


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    office_id = event.get("officeId")
    room_id = event.get("roomId")
    state = str(event.get("state", "")).upper()

    if not office_id or not room_id or state not in {"ON", "OFF"}:
        log_event("WARN", "Invalid automation schedule event", event=event)
        return {"statusCode": 400, "body": json.dumps({"error": "Invalid schedule payload"})}

    topic = f"smart-office/{office_id}/{room_id}/config"
    payload = {
        "action": "SET_STATE",
        "state": state,
        "triggeredBy": event.get("triggeredBy", "Schedule"),
    }

    iot_data = _get_iot_data_client()
    iot_data.publish(topic=topic, qos=1, payload=json.dumps(payload))
    log_event("INFO", "Published scheduled command", topic=topic, payload=payload)

    return {
        "statusCode": 200,
        "topic": topic,
        "payload": payload,
    }

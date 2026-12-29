"""Forward RoomConfig control changes from DynamoDB Streams to AWS IoT Core MQTT."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import boto3
from boto3.dynamodb.types import TypeDeserializer

_LAMBDA_ROOT = str(Path(__file__).resolve().parents[1])
if _LAMBDA_ROOT not in sys.path:
    sys.path.insert(0, _LAMBDA_ROOT)

from common.logger import log_event  # noqa: E402
from common.validation import CONTROL_FIELDS_FOR_MQTT  # noqa: E402

deserializer = TypeDeserializer()


def _deserialize(image: dict[str, Any]) -> dict[str, Any]:
    return {k: deserializer.deserialize(v) for k, v in image.items()}


def _get_iot_data_client():
    endpoint = os.environ.get("AWS_IOT_ENDPOINT")
    kwargs: dict[str, Any] = {"region_name": os.environ.get("AWS_REGION", "ap-southeast-1")}
    if endpoint and not endpoint.startswith("<"):
        kwargs["endpoint_url"] = endpoint if endpoint.startswith("http") else f"https://{endpoint}"
    return boto3.client("iot-data", **kwargs)


def _has_control_changes(event_name: str, old_data: dict[str, Any], new_data: dict[str, Any]) -> bool:
    if event_name == "INSERT":
        return any(field in new_data for field in CONTROL_FIELDS_FOR_MQTT)
    return any(old_data.get(field) != new_data.get(field) for field in CONTROL_FIELDS_FOR_MQTT)


def _build_mqtt_payload(data: dict[str, Any]) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    if "targetTemperature" in data:
        payload["temp"] = float(data["targetTemperature"])
    if "temperatureMode" in data:
        payload["tempMode"] = str(data["temperatureMode"])
    if "targetLight" in data:
        payload["light"] = int(data["targetLight"])
    if "lightMode" in data:
        payload["lightMode"] = str(data["lightMode"])
    if "targetHumidity" in data:
        payload["hum"] = float(data["targetHumidity"])
    if "humidityMode" in data:
        payload["humidMode"] = str(data["humidityMode"])
    if "autoControl" in data:
        payload["autoControl"] = str(data["autoControl"])
    return payload


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    iot = _get_iot_data_client()
    published = 0

    for record in event.get("Records", []):
        event_name = record.get("eventName")
        if event_name not in {"INSERT", "MODIFY"}:
            continue

        ddb = record.get("dynamodb", {})
        if "NewImage" not in ddb:
            continue

        new_data = _deserialize(ddb["NewImage"])
        old_data = _deserialize(ddb.get("OldImage", {})) if "OldImage" in ddb else {}

        room_id = new_data.get("roomId")
        office_id = new_data.get("officeId")
        if not room_id or not office_id:
            continue

        # Ignore telemetry-only MODIFY events to prevent infinite stream feedback loops.
        if not _has_control_changes(event_name, old_data, new_data):
            log_event("DEBUG", "Skipped non-control RoomConfig change", roomId=room_id)
            continue

        payload = _build_mqtt_payload(new_data)
        if not payload:
            continue

        topic = f"smart-office/{office_id}/{room_id}/config"
        iot.publish(topic=topic, qos=1, payload=json.dumps(payload))
        published += 1
        log_event("INFO", "Published config to MQTT", topic=topic, payload=payload)

    return {"statusCode": 200, "published": published}

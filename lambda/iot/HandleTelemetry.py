"""Ingest IoT telemetry, persist RoomLog (30d TTL), update RoomConfig, emit anomaly alerts."""

from __future__ import annotations

import json
import os
import sys
import time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import boto3

_LAMBDA_ROOT = str(Path(__file__).resolve().parents[1])
if _LAMBDA_ROOT not in sys.path:
    sys.path.insert(0, _LAMBDA_ROOT)

from common.logger import log_event  # noqa: E402

TTL_30_DAYS_SECONDS = 30 * 24 * 60 * 60
DEFAULT_TEMP_MAX = Decimal("35")
DEFAULT_HUMIDITY_MAX = Decimal("85")
DEFAULT_COOLDOWN_SECONDS = 900  # 15 minutes


def _to_decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return dec if dec.is_finite() else None


def _detect_anomalies(payload: dict[str, Any], room_config: dict[str, Any]) -> list[dict[str, Any]]:
    anomalies: list[dict[str, Any]] = []
    temp_max = _to_decimal(room_config.get("anomalyTempMax")) or Decimal(
        os.environ.get("ANOMALY_TEMP_MAX", str(DEFAULT_TEMP_MAX))
    )
    hum_max = _to_decimal(room_config.get("anomalyHumidityMax")) or Decimal(
        os.environ.get("ANOMALY_HUMIDITY_MAX", str(DEFAULT_HUMIDITY_MAX))
    )

    temp = _to_decimal(payload.get("temperature"))
    if temp is not None and temp > temp_max:
        anomalies.append({"metric": "temperature", "value": float(temp), "threshold": float(temp_max)})

    hum = _to_decimal(payload.get("humidity"))
    if hum is not None and hum > hum_max:
        anomalies.append({"metric": "humidity", "value": float(hum), "threshold": float(hum_max)})

    return anomalies


def _emit_anomaly_event(
    events_client: Any,
    office_id: str,
    room_id: str,
    anomalies: list[dict[str, Any]],
    timestamp: int,
) -> None:
    detail = {
        "officeId": office_id,
        "roomId": room_id,
        "timestamp": timestamp,
        "anomalies": anomalies,
    }
    events_client.put_events(
        Entries=[
            {
                "Source": "com.smartoffice.iot",
                "DetailType": "sensor.anomaly",
                "Detail": json.dumps(detail),
                "EventBusName": os.environ.get("EVENT_BUS_NAME", "default"),
            }
        ]
    )


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    region = os.environ.get("AWS_REGION", "ap-southeast-1")
    dynamodb = boto3.resource("dynamodb", region_name=region)
    log_table = dynamodb.Table(os.environ["ROOM_LOG_TABLE"])
    config_table = dynamodb.Table(os.environ["ROOM_CONFIG_TABLE"])
    cooldown_seconds = int(os.environ.get("ANOMALY_COOLDOWN_SECONDS", str(DEFAULT_COOLDOWN_SECONDS)))

    room_id = event.get("roomId")
    office_id = event.get("officeId")
    if not room_id or not office_id:
        log_event("WARN", "Rejected telemetry missing roomId or officeId", event=event)
        return {"status": "error", "message": "Missing roomId or officeId"}

    try:
        timestamp = int(event.get("timestamp") or time.time())
        if timestamp > 10**12:
            # Normalize epoch milliseconds to seconds for DynamoDB TTL.
            timestamp //= 1000
    except (ValueError, TypeError):
        timestamp = int(time.time())

    # Validate numeric readings safely so malformed packets do not crash the batch.
    temp = _to_decimal(event.get("temperature")) if "temperature" in event else None
    hum = _to_decimal(event.get("humidity")) if "humidity" in event else None
    light = _to_decimal(event.get("light")) if "light" in event else None

    for key, val in (("temperature", temp), ("humidity", hum), ("light", light)):
        if key in event and val is None:
            log_event("WARN", "Rejected telemetry with invalid numeric field", roomId=room_id, field=key)
            return {"status": "error", "message": f"Invalid numeric field: {key}"}

    log_item: dict[str, Any] = {
        "roomId": room_id,
        "officeId": office_id,
        "timestamp": timestamp,
        "expireAt": timestamp + TTL_30_DAYS_SECONDS,
        "raw_data": json.dumps(event),
    }
    if temp is not None:
        log_item["temperature"] = temp
    if hum is not None:
        log_item["humidity"] = hum
    if light is not None:
        log_item["light"] = light

    log_table.put_item(Item=log_item)
    log_event("INFO", "Saved telemetry log", roomId=room_id, officeId=office_id, timestamp=timestamp)

    room_config: dict[str, Any] = {}
    anomaly_sent = False
    try:
        existing = config_table.get_item(Key={"roomId": room_id, "officeId": office_id})
        room_config = existing.get("Item", {})

        update_parts = ["lastActivity = :ts"]
        expr_values: dict[str, Any] = {":ts": timestamp}
        if temp is not None:
            update_parts.append("currentTemperature = :t")
            expr_values[":t"] = temp
        if hum is not None:
            update_parts.append("currentHumidity = :h")
            expr_values[":h"] = hum
        if light is not None:
            update_parts.append("currentLight = :l")
            expr_values[":l"] = light

        anomalies = _detect_anomalies(event, room_config)
        last_alert_ts = int(room_config.get("lastAnomalyAlertAt", 0) or 0)
        if anomalies and (timestamp - last_alert_ts) >= cooldown_seconds:
            events_client = boto3.client("events", region_name=region)
            _emit_anomaly_event(events_client, office_id, room_id, anomalies, timestamp)
            update_parts.append("lastAnomalyAlertAt = :alert_ts")
            expr_values[":alert_ts"] = timestamp
            anomaly_sent = True
            log_event("WARN", "Emitted sensor anomaly alert", roomId=room_id, anomalies=anomalies)

        config_table.update_item(
            Key={"roomId": room_id, "officeId": office_id},
            UpdateExpression="SET " + ", ".join(update_parts),
            ConditionExpression="attribute_exists(roomId) AND attribute_exists(officeId)",
            ExpressionAttributeValues=expr_values,
        )
    except Exception as exc:
        # Telemetry log is already persisted; keep partial config/alert failures non-fatal.
        log_event("WARN", "Failed updating RoomConfig or emitting anomaly", roomId=room_id, error=str(exc))

    return {"status": "success", "anomalySent": anomaly_sent}

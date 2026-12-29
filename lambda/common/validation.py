"""Input validation and IoT naming helpers."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

ALLOWED_ROOM_CONFIG_FIELDS = frozenset(
    {
        "temperatureMode",
        "humidityMode",
        "lightMode",
        "targetTemperature",
        "targetHumidity",
        "targetLight",
        "autoOnTime",
        "autoOffTime",
        "autoControl",
    }
)

CONTROL_FIELDS_FOR_MQTT = frozenset(
    {
        "temperatureMode",
        "humidityMode",
        "lightMode",
        "targetTemperature",
        "targetHumidity",
        "targetLight",
        "autoControl",
    }
)

VALID_MODES = frozenset({"auto", "manual"})
VALID_AUTO_CONTROL = frozenset({"ON", "OFF"})
_HHMM_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
_THING_SANITIZE_RE = re.compile(r"[^a-zA-Z0-9:_-]+")


def validate_hhmm(value: Any) -> bool:
    return isinstance(value, str) and bool(_HHMM_RE.match(value.strip()))


def sanitize_thing_name(raw_name: str) -> str:
    """Keep characters permitted by AWS IoT Core Thing names (max 128 chars)."""
    cleaned = _THING_SANITIZE_RE.sub("-", raw_name).strip("-")
    return (cleaned or "smart-office-device")[:128]


def _to_decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool):
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return dec if dec.is_finite() else None


def validate_room_config_updates(updates: Any) -> tuple[dict[str, Any], list[str]]:
    """Filter and validate the 9 whitelisted room config update fields.

    Returns ``(validated_updates, errors)``.
    """
    if not isinstance(updates, dict) or not updates:
        return {}, ["updates must be a non-empty object"]

    validated: dict[str, Any] = {}
    errors: list[str] = []

    for key, value in updates.items():
        if key not in ALLOWED_ROOM_CONFIG_FIELDS:
            continue

        if key in {"temperatureMode", "humidityMode", "lightMode"}:
            if value not in VALID_MODES:
                errors.append(f"{key} must be 'auto' or 'manual'")
            else:
                validated[key] = value
        elif key == "autoControl":
            if value not in VALID_AUTO_CONTROL:
                errors.append("autoControl must be 'ON' or 'OFF'")
            else:
                validated[key] = value
        elif key in {"autoOnTime", "autoOffTime"}:
            if not validate_hhmm(value):
                errors.append(f"{key} must be in HH:MM format (00:00-23:59)")
            else:
                validated[key] = value.strip()
        elif key == "targetTemperature":
            dec = _to_decimal(value)
            if dec is None or dec < Decimal("16") or dec > Decimal("35"):
                errors.append("targetTemperature must be a number between 16 and 35")
            else:
                validated[key] = dec
        elif key == "targetHumidity":
            dec = _to_decimal(value)
            if dec is None or dec < Decimal("20") or dec > Decimal("95"):
                errors.append("targetHumidity must be a number between 20 and 95")
            else:
                validated[key] = dec
        elif key == "targetLight":
            dec = _to_decimal(value)
            if dec is None or dec < Decimal("0") or dec % 1 != 0:
                errors.append("targetLight must be a non-negative integer")
            else:
                validated[key] = int(dec)

    if not validated and not errors:
        errors.append("No valid fields provided in updates")

    return validated, errors

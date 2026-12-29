"""HTTP response helpers with Decimal encoding and CORS allowlist."""

from __future__ import annotations

import json
import os
from decimal import Decimal
from typing import Any


class DecimalEncoder(json.JSONEncoder):
    """Serialize DynamoDB Decimal values as int or float."""

    def default(self, obj: Any) -> Any:
        if isinstance(obj, Decimal):
            return int(obj) if obj % 1 == 0 else float(obj)
        return super().default(obj)


def get_allowed_origins() -> list[str]:
    raw = os.environ.get("ALLOWED_ORIGINS", "http://localhost:5173")
    origins = [item.strip() for item in raw.split(",") if item.strip()]
    return origins or ["http://localhost:5173"]


def build_cors_headers(event: dict[str, Any] | None = None, methods: str = "GET,POST,PUT,DELETE,OPTIONS") -> dict[str, str]:
    allowed = get_allowed_origins()
    req_headers = (event or {}).get("headers") or {}
    origin = req_headers.get("origin") or req_headers.get("Origin")

    if "*" in allowed:
        allow_origin = "*"
    elif origin and origin in allowed:
        allow_origin = origin
    else:
        allow_origin = allowed[0]

    return {
        "Access-Control-Allow-Origin": allow_origin,
        "Access-Control-Allow-Headers": "Content-Type,Authorization",
        "Access-Control-Allow-Methods": methods,
        "Vary": "Origin",
        "Content-Type": "application/json",
    }


def json_response(
    status_code: int,
    body: dict[str, Any] | str,
    event: dict[str, Any] | None = None,
    methods: str = "GET,POST,PUT,DELETE,OPTIONS",
) -> dict[str, Any]:
    payload = body if isinstance(body, str) else json.dumps(body, cls=DecimalEncoder)
    return {
        "statusCode": status_code,
        "headers": build_cors_headers(event, methods=methods),
        "body": payload,
    }


def options_response(
    event: dict[str, Any] | None = None,
    methods: str = "GET,POST,PUT,DELETE,OPTIONS",
) -> dict[str, Any]:
    return {
        "statusCode": 200,
        "headers": build_cors_headers(event, methods=methods),
        "body": "",
    }

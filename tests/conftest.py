"""Shared pytest fixtures for Smart Office Lambda unit tests."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
LAMBDA_ROOT = REPO_ROOT / "lambda"
if str(LAMBDA_ROOT) not in sys.path:
    sys.path.insert(0, str(LAMBDA_ROOT))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@pytest.fixture(autouse=True)
def aws_test_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_SECURITY_TOKEN", "testing")
    monkeypatch.setenv("AWS_SESSION_TOKEN", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-southeast-1")
    monkeypatch.setenv("AWS_REGION", "ap-southeast-1")
    monkeypatch.setenv("OFFICE_TABLE", "OfficeTable")
    monkeypatch.setenv("MANAGER_TABLE", "ManagerTable")
    monkeypatch.setenv("ROOM_CONFIG_TABLE", "RoomConfigTable")
    monkeypatch.setenv("ROOM_LOG_TABLE", "RoomLogTable")
    monkeypatch.setenv("SENSOR_LOG_TABLE", "RoomLogTable")
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://app.example.com,http://localhost:5173")
    monkeypatch.setenv("IOT_DEVICE_POLICY_NAME", "SmartOffice-IoT-Core-Dev-DevicePolicy")
    monkeypatch.setenv("ANOMALY_TEMP_MAX", "35")
    monkeypatch.setenv("ANOMALY_HUMIDITY_MAX", "85")
    monkeypatch.setenv("ANOMALY_COOLDOWN_SECONDS", "900")
    monkeypatch.setenv("EVENT_BUS_NAME", "default")


def auth_event(
    *,
    groups: list[str] | str = "Admin",
    org_alias: str = "acme",
    email: str = "admin@acme.test",
    method: str = "GET",
    origin: str = "https://app.example.com",
    body: str | None = None,
    query: dict[str, str] | None = None,
) -> dict:
    event: dict = {
        "httpMethod": method,
        "headers": {"Origin": origin},
        "requestContext": {
            "authorizer": {
                "claims": {
                    "cognito:groups": groups,
                    "custom:orgAlias": org_alias,
                    "email": email,
                }
            }
        },
    }
    if body is not None:
        event["body"] = body
    if query is not None:
        event["queryStringParameters"] = query
    return event

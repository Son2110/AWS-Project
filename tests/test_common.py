"""Unit tests for lambda/common helpers."""

from __future__ import annotations

import json
from decimal import Decimal

from common.auth import authorize_request
from common.logger import REDACTED, _redact
from common.response import DecimalEncoder, build_cors_headers
from common.validation import sanitize_thing_name, validate_hhmm, validate_room_config_updates
from conftest import auth_event


def test_decimal_encoder_int_and_float() -> None:
    encoded = json.dumps({"temp": Decimal("25.5"), "light": Decimal("300")}, cls=DecimalEncoder)
    assert json.loads(encoded) == {"temp": 25.5, "light": 300}


def test_cors_allowlist_matches_allowed_origin() -> None:
    allowed_headers = build_cors_headers({"headers": {"Origin": "https://app.example.com"}})
    assert allowed_headers["Access-Control-Allow-Origin"] == "https://app.example.com"

    disallowed_headers = build_cors_headers({"headers": {"Origin": "https://evil.example.net"}})
    assert disallowed_headers["Access-Control-Allow-Origin"] == "https://app.example.com"


def test_logger_redacts_sensitive_keys() -> None:
    redacted = _redact({"thingName": "Room1", "privateKey": "SECRET", "nested": {"password": "123"}})
    assert redacted["thingName"] == "Room1"
    assert redacted["privateKey"] == REDACTED
    assert redacted["nested"]["password"] == REDACTED


def test_authorize_request_rbac_and_tenant_isolation() -> None:
    ok, status, _msg, _ = authorize_request({"httpMethod": "GET"}, {"Admin"})
    assert not ok and status == 401

    mgr_ev = auth_event(groups="Manager", org_alias="acme")
    ok, status, _msg, _ = authorize_request(mgr_ev, {"Admin"}, "acme")
    assert not ok and status == 403

    admin_ev = auth_event(groups="Admin", org_alias="acme")
    ok, status, _msg, _ = authorize_request(admin_ev, {"Admin"}, "other-org")
    assert not ok and status == 403

    ok, status, _msg, claims = authorize_request(admin_ev, {"Admin"}, "acme")
    assert ok and status == 200 and claims["custom:orgAlias"] == "acme"

    # Missing tenant claim fails closed when require_org=True (default).
    missing_org_ev = auth_event(groups="Admin", org_alias="")
    ok, status, _msg, _ = authorize_request(missing_org_ev, {"Admin"})
    assert not ok and status == 403


def test_validate_room_config_updates() -> None:
    good, errors = validate_room_config_updates(
        {
            "targetTemperature": 24.5,
            "targetHumidity": 55,
            "targetLight": 350,
            "temperatureMode": "auto",
            "autoControl": "ON",
            "autoOnTime": "08:30",
            "autoOffTime": "18:00",
            "ignoredField": "should-be-dropped",
        }
    )
    assert not errors
    assert "ignoredField" not in good
    assert good["targetLight"] == 350
    assert good["targetTemperature"] == Decimal("24.5")

    _bad, bad_errors = validate_room_config_updates(
        {"targetTemperature": 99, "autoOnTime": "25:00", "autoControl": "MAYBE"}
    )
    assert len(bad_errors) == 3


def test_hhmm_and_sanitize_thing_name() -> None:
    assert validate_hhmm("00:00")
    assert validate_hhmm("23:59")
    assert not validate_hhmm("24:00")
    assert sanitize_thing_name("Văn Phòng 1 / room-101") == "V-n-Ph-ng-1-room-101"

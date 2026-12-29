"""Unit tests for EventBridge AutomationSetup and AutomationHandler Lambdas."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import boto3
import pytest
from moto import mock_aws

from automation import AutomationHandler, AutomationSetup


def test_hhmm_vn_to_utc_cron() -> None:
    assert AutomationSetup.hhmm_vn_to_utc_cron("08:30") == "cron(30 1 * * ? *)"
    assert AutomationSetup.hhmm_vn_to_utc_cron("02:15") == "cron(15 19 * * ? *)"
    with pytest.raises(ValueError):
        AutomationSetup.hhmm_vn_to_utc_cron("bad-time")


@mock_aws
def test_automation_setup_creates_and_deletes_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "AUTOMATION_HANDLER_ARN",
        "arn:aws:lambda:ap-southeast-1:123456789012:function:AutomationHandler",
    )
    events_client = boto3.client("events", region_name="ap-southeast-1")

    insert_event = {
        "Records": [
            {
                "eventName": "INSERT",
                "dynamodb": {
                    "NewImage": {
                        "roomId": {"S": "room-101"},
                        "officeId": {"S": "office-01"},
                        "autoControl": {"S": "ON"},
                        "autoOnTime": {"S": "08:00"},
                        "autoOffTime": {"S": "18:30"},
                    }
                },
            }
        ]
    }
    res = AutomationSetup.lambda_handler(insert_event, None)
    assert res["processed"] == 1
    assert len(res["updatedRules"]) == 2
    on_name = AutomationSetup.rule_name_for("room-101", "ON", "office-01")
    off_name = AutomationSetup.rule_name_for("room-101", "OFF", "office-01")
    assert on_name.startswith("Room_") and on_name.endswith("_Auto_ON") and len(on_name) <= 64
    assert off_name.startswith("Room_") and off_name.endswith("_Auto_OFF") and len(off_name) <= 64
    # Different offices with the same roomId must never collide.
    assert on_name != AutomationSetup.rule_name_for("room-101", "ON", "office-02")

    on_rule = events_client.describe_rule(Name=on_name)
    assert on_rule["ScheduleExpression"] == "cron(0 1 * * ? *)"
    off_rule = events_client.describe_rule(Name=off_name)
    assert off_rule["ScheduleExpression"] == "cron(30 11 * * ? *)"

    disable_event = {
        "Records": [
            {
                "eventName": "MODIFY",
                "dynamodb": {
                    "OldImage": {
                        "roomId": {"S": "room-101"},
                        "officeId": {"S": "office-01"},
                        "autoControl": {"S": "ON"},
                        "autoOnTime": {"S": "08:00"},
                        "autoOffTime": {"S": "18:30"},
                    },
                    "NewImage": {
                        "roomId": {"S": "room-101"},
                        "officeId": {"S": "office-01"},
                        "autoControl": {"S": "OFF"},
                        "autoOnTime": {"S": "08:00"},
                        "autoOffTime": {"S": "18:30"},
                    },
                },
            }
        ]
    }
    res_off = AutomationSetup.lambda_handler(disable_event, None)
    assert on_name in res_off["deletedRules"]
    assert off_name in res_off["deletedRules"]


def test_automation_handler_publishes_unified_topic() -> None:
    mock_iot = MagicMock()
    with patch.object(AutomationHandler, "_get_iot_data_client", return_value=mock_iot):
        res = AutomationHandler.lambda_handler(
            {"officeId": "office-01", "roomId": "room-101", "state": "ON", "triggeredBy": "Schedule"},
            None,
        )
    assert res["statusCode"] == 200
    assert res["topic"] == "smart-office/office-01/room-101/config"
    mock_iot.publish.assert_called_once()
    args = mock_iot.publish.call_args.kwargs
    assert args["qos"] == 1
    assert json.loads(args["payload"]) == {"action": "SET_STATE", "state": "ON", "triggeredBy": "Schedule"}

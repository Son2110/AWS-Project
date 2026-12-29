"""Unit tests for IoT Lambdas (telemetry, stream, create, update, delete)."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import boto3
from moto import mock_aws

from conftest import auth_event
from iot import CreateRoomConfig, DeleteRoomConfig, HandleTelemetry, StreamRoomConfig, UpdateRoomConfig


def _create_room_tables(region: str = "ap-southeast-1") -> None:
    ddb = boto3.resource("dynamodb", region_name=region)
    ddb.create_table(
        TableName="OfficeTable",
        KeySchema=[
            {"AttributeName": "orgAlias", "KeyType": "HASH"},
            {"AttributeName": "entityId", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "orgAlias", "AttributeType": "S"},
            {"AttributeName": "entityId", "AttributeType": "S"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    ddb.create_table(
        TableName="RoomConfigTable",
        KeySchema=[
            {"AttributeName": "roomId", "KeyType": "HASH"},
            {"AttributeName": "officeId", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "roomId", "AttributeType": "S"},
            {"AttributeName": "officeId", "AttributeType": "S"},
        ],
        GlobalSecondaryIndexes=[
            {
                "IndexName": "officeId-roomId-index",
                "KeySchema": [
                    {"AttributeName": "officeId", "KeyType": "HASH"},
                    {"AttributeName": "roomId", "KeyType": "RANGE"},
                ],
                "Projection": {"ProjectionType": "ALL"},
            }
        ],
        BillingMode="PAY_PER_REQUEST",
    )
    ddb.create_table(
        TableName="RoomLogTable",
        KeySchema=[
            {"AttributeName": "roomId", "KeyType": "HASH"},
            {"AttributeName": "timestamp", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "roomId", "AttributeType": "S"},
            {"AttributeName": "timestamp", "AttributeType": "N"},
        ],
        BillingMode="PAY_PER_REQUEST",
    )


@mock_aws
def test_handle_telemetry_saves_ttl_and_enforces_anomaly_cooldown() -> None:
    _create_room_tables()
    ddb = boto3.resource("dynamodb", region_name="ap-southeast-1")
    config_table = ddb.Table("RoomConfigTable")
    log_table = ddb.Table("RoomLogTable")
    config_table.put_item(Item={"roomId": "r1", "officeId": "o1"})

    bad = HandleTelemetry.lambda_handler({"roomId": "r1"}, None)
    assert bad["status"] == "error"

    first = HandleTelemetry.lambda_handler(
        {"roomId": "r1", "officeId": "o1", "timestamp": 1700000000, "temperature": 39.5, "humidity": 55, "light": 320},
        None,
    )
    assert first["status"] == "success"
    assert first["anomalySent"] is True

    saved_log = log_table.get_item(Key={"roomId": "r1", "timestamp": 1700000000})["Item"]
    assert saved_log["expireAt"] == 1700000000 + (30 * 24 * 60 * 60)

    # Within 15-minute cooldown window -> anomaly alert suppressed.
    second = HandleTelemetry.lambda_handler(
        {"roomId": "r1", "officeId": "o1", "timestamp": 1700000300, "temperature": 40.0},
        None,
    )
    assert second["status"] == "success"
    assert second["anomalySent"] is False


def test_stream_room_config_skips_telemetry_only_updates() -> None:
    mock_iot = MagicMock()
    telemetry_only = {
        "Records": [
            {
                "eventName": "MODIFY",
                "dynamodb": {
                    "OldImage": {
                        "roomId": {"S": "r1"},
                        "officeId": {"S": "o1"},
                        "targetTemperature": {"N": "25"},
                        "currentTemperature": {"N": "24"},
                    },
                    "NewImage": {
                        "roomId": {"S": "r1"},
                        "officeId": {"S": "o1"},
                        "targetTemperature": {"N": "25"},
                        "currentTemperature": {"N": "26"},
                    },
                },
            }
        ]
    }
    config_change = {
        "Records": [
            {
                "eventName": "MODIFY",
                "dynamodb": {
                    "OldImage": {
                        "roomId": {"S": "r1"},
                        "officeId": {"S": "o1"},
                        "targetTemperature": {"N": "25"},
                    },
                    "NewImage": {
                        "roomId": {"S": "r1"},
                        "officeId": {"S": "o1"},
                        "targetTemperature": {"N": "22"},
                        "targetLight": {"N": "400"},
                    },
                },
            }
        ]
    }
    with patch.object(StreamRoomConfig, "_get_iot_data_client", return_value=mock_iot):
        r1 = StreamRoomConfig.lambda_handler(telemetry_only, None)
        r2 = StreamRoomConfig.lambda_handler(config_change, None)

    assert r1["published"] == 0
    assert r2["published"] == 1
    assert mock_iot.publish.call_args.kwargs["topic"] == "smart-office/o1/r1/config"


@mock_aws
def test_room_create_update_delete_lifecycle() -> None:
    _create_room_tables()
    ddb = boto3.resource("dynamodb", region_name="ap-southeast-1")
    ddb.Table("OfficeTable").put_item(
        Item={"orgAlias": "acme", "entityId": "OFFICE#off-1", "officeId": "off-1", "name": "HQ"}
    )
    iot = boto3.client("iot", region_name="ap-southeast-1")
    iot.create_policy(
        policyName="SmartOffice-IoT-Core-Dev-DevicePolicy",
        policyDocument=json.dumps({"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": "*", "Resource": "*"}]}),
    )

    create_ev = auth_event(
        groups="Manager",
        org_alias="acme",
        method="POST",
        body=json.dumps({"officeId": "off-1", "roomId": "r-101", "orgAlias": "acme"}),
    )
    create_res = CreateRoomConfig.lambda_handler(create_ev, None)
    assert create_res["statusCode"] == 200
    created_body = json.loads(create_res["body"])
    assert "privateKey" in created_body
    # privateKey must NOT be persisted in DynamoDB.
    item = ddb.Table("RoomConfigTable").get_item(Key={"roomId": "r-101", "officeId": "off-1"})["Item"]
    assert "privateKey" not in item
    assert item["targetLight"] == 300

    update_ev = auth_event(
        groups="Manager",
        org_alias="acme",
        method="POST",
        body=json.dumps(
            {
                "officeId": "off-1",
                "roomId": "r-101",
                "orgAlias": "acme",
                "updates": {"targetTemperature": 23.5, "autoControl": "ON", "autoOnTime": "08:00"},
            }
        ),
    )
    update_res = UpdateRoomConfig.lambda_handler(update_ev, None)
    assert update_res["statusCode"] == 200

    delete_ev = auth_event(
        groups="Manager",
        org_alias="acme",
        method="DELETE",
        body=json.dumps({"officeId": "off-1", "roomId": "r-101", "orgAlias": "acme"}),
    )
    delete_res = DeleteRoomConfig.lambda_handler(delete_ev, None)
    assert delete_res["statusCode"] == 200
    assert "Item" not in ddb.Table("RoomConfigTable").get_item(Key={"roomId": "r-101", "officeId": "off-1"})

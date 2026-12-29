"""Unit tests for CRUD and read-only Lambdas with RBAC, GSI, and limits."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import boto3
from moto import mock_aws

from conftest import auth_event
from crud import CreateOfficeAndManager, DeleteOfficeAndManager, UpdateOfficeAndManager, UpdateProfile

_READONLY_DIR = str(Path(__file__).resolve().parents[1] / "lambda" / "read-only")
if _READONLY_DIR not in sys.path:
    sys.path.insert(0, _READONLY_DIR)

import GetData  # noqa: E402
import GetOfficeDetail  # noqa: E402
import ListOfficeAndManager  # noqa: E402
import ListRoom  # noqa: E402


def _setup_tables() -> None:
    ddb = boto3.resource("dynamodb", region_name="ap-southeast-1")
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
        TableName="ManagerTable",
        KeySchema=[
            {"AttributeName": "orgAlias", "KeyType": "HASH"},
            {"AttributeName": "userId", "KeyType": "RANGE"},
        ],
        AttributeDefinitions=[
            {"AttributeName": "orgAlias", "AttributeType": "S"},
            {"AttributeName": "userId", "AttributeType": "S"},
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
def test_office_and_manager_crud_flow() -> None:
    _setup_tables()

    # Manager cannot call Admin endpoint.
    forbidden = CreateOfficeAndManager.lambda_handler(
        auth_event(
            groups="Manager",
            org_alias="acme",
            method="POST",
            body=json.dumps({"orgAlias": "acme", "officeName": "HQ", "managerEmail": "m@acme.test"}),
        ),
        None,
    )
    assert forbidden["statusCode"] == 403

    create_res = CreateOfficeAndManager.lambda_handler(
        auth_event(
            groups="Admin",
            org_alias="acme",
            method="POST",
            body=json.dumps(
                {
                    "orgAlias": "acme",
                    "officeName": "HQ",
                    "address": "123 Street",
                    "managerEmail": "mgr@acme.test",
                    "managerName": "Alice",
                }
            ),
        ),
        None,
    )
    assert create_res["statusCode"] == 200
    office_id = json.loads(create_res["body"])["officeId"]

    list_res = ListOfficeAndManager.lambda_handler(
        auth_event(groups="Admin", org_alias="acme", query={"orgAlias": "acme"}),
        None,
    )
    assert list_res["statusCode"] == 200
    assert json.loads(list_res["body"])["count"] == 1

    detail_res = GetOfficeDetail.lambda_handler(
        auth_event(groups="Admin", org_alias="acme", query={"orgAlias": "acme", "officeId": office_id}),
        None,
    )
    assert detail_res["statusCode"] == 200
    assert json.loads(detail_res["body"])["office"]["manager"]["managerEmail"] == "mgr@acme.test"

    update_res = UpdateOfficeAndManager.lambda_handler(
        auth_event(
            groups="Admin",
            org_alias="acme",
            method="PUT",
            body=json.dumps(
                {
                    "target": "OFFICE",
                    "orgAlias": "acme",
                    "officeId": office_id,
                    "updates": {"name": "HQ Updated"},
                }
            ),
        ),
        None,
    )
    assert update_res["statusCode"] == 200

    # Seed a room attached to the office to verify DELETE_OFFICE cascades cleanly.
    ddb = boto3.resource("dynamodb", region_name="ap-southeast-1")
    ddb.Table("RoomConfigTable").put_item(
        Item={"roomId": "cascade-r1", "officeId": office_id, "orgAlias": "acme", "thingName": "HQ_cascade-r1"}
    )
    iot = boto3.client("iot", region_name="ap-southeast-1")
    iot.create_thing(thingName="HQ_cascade-r1")

    del_res = DeleteOfficeAndManager.lambda_handler(
        auth_event(
            groups="Admin",
            org_alias="acme",
            method="DELETE",
            body=json.dumps({"action": "DELETE_OFFICE", "orgAlias": "acme", "officeId": office_id}),
        ),
        None,
    )
    assert del_res["statusCode"] == 200
    assert json.loads(del_res["body"])["deletedRooms"] == 1
    assert "Item" not in ddb.Table("RoomConfigTable").get_item(Key={"roomId": "cascade-r1", "officeId": office_id})


@mock_aws
def test_update_profile_self_only() -> None:
    _setup_tables()
    ddb = boto3.resource("dynamodb", region_name="ap-southeast-1")
    ddb.Table("OfficeTable").put_item(
        Item={"orgAlias": "acme", "entityId": "USER#me@acme.test", "name": "Old"}
    )

    cross_user = UpdateProfile.lambda_handler(
        auth_event(
            groups="Manager",
            org_alias="acme",
            email="me@acme.test",
            method="PUT",
            body=json.dumps({"orgAlias": "acme", "email": "other@acme.test", "updates": {"name": "Hack"}}),
        ),
        None,
    )
    assert cross_user["statusCode"] == 403

    ok_res = UpdateProfile.lambda_handler(
        auth_event(
            groups="Manager",
            org_alias="acme",
            email="me@acme.test",
            method="PUT",
            body=json.dumps({"orgAlias": "acme", "email": "me@acme.test", "updates": {"name": "New"}}),
        ),
        None,
    )
    assert ok_res["statusCode"] == 200


@mock_aws
def test_list_room_uses_gsi_and_get_data_caps_limit() -> None:
    _setup_tables()
    ddb = boto3.resource("dynamodb", region_name="ap-southeast-1")
    ddb.Table("OfficeTable").put_item(
        Item={"orgAlias": "acme", "entityId": "OFFICE#off-1", "officeId": "off-1", "name": "HQ"}
    )
    ddb.Table("RoomConfigTable").put_item(
        Item={"roomId": "r1", "officeId": "off-1", "orgAlias": "acme", "thingName": "HQ_r1"}
    )
    ddb.Table("RoomConfigTable").put_item(
        Item={"roomId": "r2", "officeId": "off-2", "orgAlias": "other", "thingName": "Branch_r2"}
    )

    # Cross-tenant office listing is denied.
    cross_tenant = ListRoom.lambda_handler(
        auth_event(groups="Manager", org_alias="acme", query={"officeId": "off-2"}),
        None,
    )
    assert cross_tenant["statusCode"] == 403

    list_res = ListRoom.lambda_handler(
        auth_event(groups="Manager", org_alias="acme", query={"officeId": "off-1", "orgAlias": "acme"}),
        None,
    )
    assert list_res["statusCode"] == 200
    body = json.loads(list_res["body"])
    assert body["roomCount"] == 1
    assert body["rooms"][0]["connectionStatus"] == "OFFLINE"

    log_table = ddb.Table("RoomLogTable")
    for ts in range(1, 5):
        log_table.put_item(Item={"roomId": "r1", "officeId": "off-1", "timestamp": ts, "temperature": 25})
    # Another tenant's log sharing the same roomId must NOT leak into off-1 results.
    log_table.put_item(Item={"roomId": "r1", "officeId": "off-2", "timestamp": 99, "temperature": 42})

    # Cross-tenant sensor log read is denied.
    cross_log = GetData.lambda_handler(
        auth_event(groups="Manager", org_alias="acme", query={"roomId": "r2"}),
        None,
    )
    assert cross_log["statusCode"] == 403

    data_res = GetData.lambda_handler(
        auth_event(groups="Manager", org_alias="acme", query={"roomId": "r1", "limit": "9999"}),
        None,
    )
    assert data_res["statusCode"] == 200
    data_body = json.loads(data_res["body"])
    assert data_body["data_count"] == 4
    assert all(item["officeId"] == "off-1" for item in data_body["data"])

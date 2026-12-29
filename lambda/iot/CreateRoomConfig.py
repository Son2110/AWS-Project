"""Create a room and provision its AWS IoT Thing + X.509 certificate once."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import boto3
from botocore.exceptions import ClientError

_LAMBDA_ROOT = str(Path(__file__).resolve().parents[1])
if _LAMBDA_ROOT not in sys.path:
    sys.path.insert(0, _LAMBDA_ROOT)

from common.auth import authorize_request, get_org_alias  # noqa: E402
from common.logger import log_event  # noqa: E402
from common.response import json_response, options_response  # noqa: E402
from common.validation import sanitize_thing_name  # noqa: E402


def _rollback_iot(iot_client: Any, thing_name: str, cert_arn: str | None, policy_name: str) -> None:
    try:
        if cert_arn:
            cert_id = cert_arn.split("/")[-1]
            try:
                iot_client.detach_thing_principal(thingName=thing_name, principal=cert_arn)
            except Exception:
                pass
            try:
                iot_client.detach_policy(policyName=policy_name, target=cert_arn)
            except Exception:
                pass
            try:
                iot_client.update_certificate(certificateId=cert_id, newStatus="INACTIVE")
                iot_client.delete_certificate(certificateId=cert_id)
            except Exception:
                pass
        iot_client.delete_thing(thingName=thing_name)
    except Exception as exc:
        log_event("WARN", "IoT rollback warning", thingName=thing_name, error=str(exc))


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    if event.get("httpMethod") == "OPTIONS":
        return options_response(event, methods="POST,OPTIONS")

    try:
        body = json.loads(event.get("body") or "{}")
        office_id = body.get("officeId")
        room_id = body.get("roomId")
        org_alias = body.get("orgAlias")

        ok, status, msg, claims = authorize_request(event, {"Admin", "Manager"}, org_alias)
        if not ok:
            return json_response(status, {"message": msg}, event, methods="POST,OPTIONS")

        org_alias = get_org_alias(claims)
        if not office_id or not room_id:
            return json_response(400, {"message": "Missing officeId or roomId"}, event, methods="POST,OPTIONS")

        region = os.environ.get("AWS_REGION", "ap-southeast-1")
        dynamodb = boto3.resource("dynamodb", region_name=region)
        table = dynamodb.Table(os.environ["ROOM_CONFIG_TABLE"])
        office_table_name = os.environ.get("OFFICE_TABLE", "OfficeTable")
        policy_name = os.environ.get("IOT_DEVICE_POLICY_NAME", "SmartOffice-IoT-Core-Dev-DevicePolicy")
        iot_endpoint = os.environ.get("AWS_IOT_ENDPOINT", "")

        # Verify target office belongs strictly to the caller's tenant.
        office_resp = dynamodb.Table(office_table_name).get_item(
            Key={"orgAlias": org_alias, "entityId": f"OFFICE#{office_id}"}
        )
        if "Item" not in office_resp:
            return json_response(403, {"message": "Forbidden: office does not belong to your organization"}, event, methods="POST,OPTIONS")
        office_name = office_resp["Item"].get("name", office_id)

        existing = table.get_item(Key={"roomId": room_id, "officeId": office_id})
        if "Item" in existing:
            return json_response(
                409,
                {"message": f"Room {room_id} already exists in office {office_id}"},
                event,
                methods="POST,OPTIONS",
            )

        thing_name = sanitize_thing_name(f"{office_name}_{room_id}")
        iot_client = boto3.client("iot", region_name=region)

        try:
            iot_client.create_thing(
                thingName=thing_name,
                attributePayload={"attributes": {"officeId": office_id, "roomId": room_id}},
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") != "ResourceAlreadyExistsException":
                raise

        cert_resp = iot_client.create_keys_and_certificate(setAsActive=True)
        certificate_arn = cert_resp["certificateArn"]
        certificate_pem = cert_resp["certificatePem"]
        private_key = cert_resp["keyPair"]["PrivateKey"]

        try:
            iot_client.attach_policy(policyName=policy_name, target=certificate_arn)
            iot_client.attach_thing_principal(thingName=thing_name, principal=certificate_arn)

            item = {
                "roomId": room_id,
                "officeId": office_id,
                "orgAlias": org_alias or "",
                "thingName": thing_name,
                "certificateArn": certificate_arn,
                "createdAt": int(time.time()),
                "temperatureMode": "auto",
                "targetTemperature": 26,
                "humidityMode": "auto",
                "targetHumidity": 60,
                "lightMode": "auto",
                "targetLight": 300,
                "autoControl": "OFF",
                "connectionStatus": "OFFLINE",
            }
            table.put_item(Item=item)
        except Exception:
            _rollback_iot(iot_client, thing_name, certificate_arn, policy_name)
            raise

        # Never log or persist privateKey; return it once for ZIP packaging in the browser.
        log_event("INFO", "Created room and IoT Thing", roomId=room_id, officeId=office_id, thingName=thing_name)
        return json_response(
            200,
            {
                "message": "Room created & IoT Thing registered",
                "thingName": thing_name,
                "certificatePem": certificate_pem,
                "privateKey": private_key,
                "iotEndpoint": iot_endpoint,
                "rootCA": "Download from AWS Trust Services (AmazonRootCA1.pem)",
            },
            event,
            methods="POST,OPTIONS",
        )
    except Exception as exc:
        log_event("ERROR", "CreateRoomConfig failed", error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="POST,OPTIONS")

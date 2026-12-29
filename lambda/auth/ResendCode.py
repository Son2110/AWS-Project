"""Resend Cognito signup confirmation code."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import boto3
from botocore.exceptions import ClientError

_LAMBDA_ROOT = str(Path(__file__).resolve().parents[1])
if _LAMBDA_ROOT not in sys.path:
    sys.path.insert(0, _LAMBDA_ROOT)

from common.logger import log_event  # noqa: E402
from common.response import json_response, options_response  # noqa: E402


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    if event.get("httpMethod") == "OPTIONS":
        return options_response(event, methods="POST,OPTIONS")

    try:
        body = json.loads(event.get("body") or "{}")
        email = (body.get("email") or "").strip().lower()
        if not email:
            return json_response(400, {"message": "Missing required field: email"}, event, methods="POST,OPTIONS")

        client_id = os.environ.get("USER_POOL_CLIENT_ID") or os.environ["CLIENT_ID"]
        cognito = boto3.client("cognito-idp", region_name=os.environ.get("AWS_REGION", "ap-southeast-1"))
        cognito.resend_confirmation_code(ClientId=client_id, Username=email)
        return json_response(
            200,
            {"message": "Verification code resent successfully. Please check your email."},
            event,
            methods="POST,OPTIONS",
        )
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code == "UserNotFoundException":
            return json_response(404, {"message": "User not found"}, event, methods="POST,OPTIONS")
        if code == "InvalidParameterException":
            return json_response(400, {"message": "User is already confirmed"}, event, methods="POST,OPTIONS")
        log_event("ERROR", "ResendCode Cognito error", code=code, error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="POST,OPTIONS")
    except json.JSONDecodeError:
        return json_response(400, {"message": "Invalid JSON in request body"}, event, methods="POST,OPTIONS")
    except Exception as exc:
        log_event("ERROR", "ResendCode failed", error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="POST,OPTIONS")

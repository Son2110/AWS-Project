"""Confirm Cognito forgot password reset with OTP code and new password."""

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
        body = json.loads(event["body"]) if "body" in event and event["body"] is not None else event
        username = (body.get("username") or "").strip()
        code = (body.get("code") or "").strip()
        new_password = body.get("new_password") or ""

        if not username or not code or not new_password:
            return json_response(
                400,
                {"message": "Username, code, and new password are required"},
                event,
                methods="POST,OPTIONS",
            )

        client_id = os.environ.get("USER_POOL_CLIENT_ID") or os.environ["COGNITO_CLIENT_ID"]
        cognito = boto3.client("cognito-idp", region_name=os.environ.get("AWS_REGION", "ap-southeast-1"))
        cognito.confirm_forgot_password(
            ClientId=client_id,
            Username=username,
            ConfirmationCode=code,
            Password=new_password,
        )
        return json_response(200, {"message": "Password has been reset successfully"}, event, methods="POST,OPTIONS")
    except ClientError as exc:
        err_code = exc.response.get("Error", {}).get("Code")
        if err_code == "CodeMismatchException":
            return json_response(400, {"message": "Invalid confirmation code"}, event, methods="POST,OPTIONS")
        if err_code == "ExpiredCodeException":
            return json_response(400, {"message": "Confirmation code has expired"}, event, methods="POST,OPTIONS")
        if err_code == "InvalidPasswordException":
            return json_response(400, {"message": "Password does not meet requirements"}, event, methods="POST,OPTIONS")
        if err_code == "LimitExceededException":
            return json_response(429, {"message": "Attempt limit exceeded, please try again later"}, event, methods="POST,OPTIONS")
        log_event("ERROR", "ConfirmPassword Cognito error", code=err_code, error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="POST,OPTIONS")
    except json.JSONDecodeError:
        return json_response(400, {"message": "Invalid JSON in request body"}, event, methods="POST,OPTIONS")
    except Exception as exc:
        log_event("ERROR", "ConfirmPassword failed", error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="POST,OPTIONS")

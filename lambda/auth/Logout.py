"""Global sign out via Cognito using the caller's access token."""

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
        access_token = (body.get("access_token") or "").strip()
        if not access_token:
            return json_response(400, {"message": "Missing access_token in request body"}, event, methods="POST,OPTIONS")

        cognito = boto3.client("cognito-idp", region_name=os.environ.get("AWS_REGION", "ap-southeast-1"))
        cognito.global_sign_out(AccessToken=access_token)
        return json_response(200, {"message": "Logout successful"}, event, methods="POST,OPTIONS")
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") == "NotAuthorizedException":
            return json_response(401, {"message": "Token expired or invalid"}, event, methods="POST,OPTIONS")
        log_event("ERROR", "Logout Cognito error", error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="POST,OPTIONS")
    except json.JSONDecodeError:
        return json_response(400, {"message": "Invalid JSON in request body"}, event, methods="POST,OPTIONS")
    except Exception as exc:
        log_event("ERROR", "Logout failed", error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="POST,OPTIONS")

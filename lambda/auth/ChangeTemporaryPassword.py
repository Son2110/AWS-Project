"""Complete Cognito NEW_PASSWORD_REQUIRED challenge on first Manager login."""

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
        username = (body.get("username") or "").strip()
        new_password = body.get("newPassword") or ""
        session = body.get("session") or ""

        if not all([username, new_password, session]):
            return json_response(
                400,
                {"message": "Username, newPassword, and session are required"},
                event,
                methods="POST,OPTIONS",
            )

        client_id = os.environ.get("USER_POOL_CLIENT_ID") or os.environ["COGNITO_CLIENT_ID"]
        cognito = boto3.client("cognito-idp", region_name=os.environ.get("AWS_REGION", "ap-southeast-1"))
        response = cognito.respond_to_auth_challenge(
            ClientId=client_id,
            ChallengeName="NEW_PASSWORD_REQUIRED",
            Session=session,
            ChallengeResponses={"USERNAME": username, "NEW_PASSWORD": new_password},
        )
        auth_result = response.get("AuthenticationResult", {})
        if "AccessToken" not in auth_result:
            return json_response(500, {"message": "Failed to complete password change"}, event, methods="POST,OPTIONS")

        access_token = auth_result["AccessToken"]
        user_info = cognito.get_user(AccessToken=access_token)
        attrs = {attr["Name"]: attr["Value"] for attr in user_info.get("UserAttributes", [])}

        return json_response(
            200,
            {
                "message": "Password changed successfully",
                "access_token": access_token,
                "id_token": auth_result.get("IdToken"),
                "refresh_token": auth_result.get("RefreshToken"),
                "user": {
                    "userId": attrs.get("sub"),
                    "email": attrs.get("email"),
                    "name": attrs.get("name", ""),
                },
            },
            event,
            methods="POST,OPTIONS",
        )
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code == "InvalidPasswordException":
            return json_response(400, {"message": "Password does not meet requirements"}, event, methods="POST,OPTIONS")
        if code == "NotAuthorizedException":
            return json_response(401, {"message": "Invalid session or credentials"}, event, methods="POST,OPTIONS")
        log_event("ERROR", "ChangeTemporaryPassword Cognito error", code=code, error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="POST,OPTIONS")
    except json.JSONDecodeError:
        return json_response(400, {"message": "Invalid JSON in request body"}, event, methods="POST,OPTIONS")
    except Exception as exc:
        log_event("ERROR", "ChangeTemporaryPassword failed", error=str(exc))
        return json_response(500, {"message": "Internal server error"}, event, methods="POST,OPTIONS")

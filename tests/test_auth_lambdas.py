"""Security & contract tests for lambda/auth/* handlers."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import boto3
from botocore.exceptions import ClientError
from moto import mock_aws

_AUTH_DIR = str(Path(__file__).resolve().parents[1] / "lambda" / "auth")
if _AUTH_DIR not in sys.path:
    sys.path.insert(0, _AUTH_DIR)

import ConfirmPassword  # noqa: E402
import ForgotPassword  # noqa: E402
import Logout  # noqa: E402
import ResendCode  # noqa: E402
import Signup  # noqa: E402
import VerifySignup  # noqa: E402


def _create_office_table() -> None:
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


@mock_aws
def test_signup_reserves_org_and_sets_custom_org_alias(monkeypatch) -> None:
    _create_office_table()
    monkeypatch.setenv("USER_POOL_CLIENT_ID", "test-client")
    monkeypatch.setenv("USER_POOL_ID", "ap-southeast-1_TEST")

    mock_cognito = MagicMock()
    mock_cognito.sign_up.return_value = {"UserSub": "sub-123"}

    with patch("boto3.client", return_value=mock_cognito):
        res = Signup.lambda_handler(
            {
                "httpMethod": "POST",
                "body": json.dumps(
                    {"email": "owner@acme.test", "password": "Strong!Password1", "companyName": "acme"}
                ),
            },
            None,
        )
    assert res["statusCode"] == 200
    attrs = mock_cognito.sign_up.call_args.kwargs["UserAttributes"]
    assert {"Name": "custom:orgAlias", "Value": "acme"} in attrs

    # Duplicate org reservation is rejected with 409.
    dup = Signup.lambda_handler(
        {
            "httpMethod": "POST",
            "body": json.dumps(
                {"email": "attacker@evil.test", "password": "Strong!Password1", "companyName": "acme"}
            ),
        },
        None,
    )
    assert dup["statusCode"] == 409


@mock_aws
def test_verify_signup_blocks_org_takeover_and_not_authorized(monkeypatch) -> None:
    _create_office_table()
    monkeypatch.setenv("USER_POOL_CLIENT_ID", "test-client")
    monkeypatch.setenv("USER_POOL_ID", "ap-southeast-1_TEST")

    ddb = boto3.resource("dynamodb", region_name="ap-southeast-1")
    table = ddb.Table("OfficeTable")
    table.put_item(
        Item={
            "orgAlias": "acme",
            "entityId": "organization",
            "adminEmail": "owner@acme.test",
            "verified": False,
        }
    )

    mock_cognito = MagicMock()
    with patch("boto3.client", return_value=mock_cognito):
        # Attacker email cannot verify someone else's pending org.
        mismatch = VerifySignup.lambda_handler(
            {
                "httpMethod": "POST",
                "body": json.dumps({"email": "attacker@evil.test", "code": "123456", "companyName": "acme"}),
            },
            None,
        )
        assert mismatch["statusCode"] == 403

        # Already-confirmed user (NotAuthorizedException) must NOT be promoted to Admin.
        mock_cognito.confirm_sign_up.side_effect = ClientError(
            {"Error": {"Code": "NotAuthorizedException", "Message": "Already confirmed"}},
            "ConfirmSignUp",
        )
        blocked = VerifySignup.lambda_handler(
            {
                "httpMethod": "POST",
                "body": json.dumps({"email": "owner@acme.test", "code": "123456", "companyName": "acme"}),
            },
            None,
        )
        assert blocked["statusCode"] == 400
        mock_cognito.admin_add_user_to_group.assert_not_called()

        # Happy path verifies org and assigns Admin group.
        mock_cognito.confirm_sign_up.side_effect = None
        mock_cognito.admin_get_user.return_value = {
            "UserAttributes": [
                {"Name": "sub", "Value": "sub-owner"},
                {"Name": "custom:orgAlias", "Value": "acme"},
            ]
        }
        ok = VerifySignup.lambda_handler(
            {
                "httpMethod": "POST",
                "body": json.dumps({"email": "owner@acme.test", "code": "654321", "companyName": "acme"}),
            },
            None,
        )
        assert ok["statusCode"] == 200
        assert table.get_item(Key={"orgAlias": "acme", "entityId": "organization"})["Item"]["verified"] is True

        # Re-verification after verified=True is rejected.
        already = VerifySignup.lambda_handler(
            {
                "httpMethod": "POST",
                "body": json.dumps({"email": "owner@acme.test", "code": "654321", "companyName": "acme"}),
            },
            None,
        )
        assert already["statusCode"] == 409


def test_auth_handlers_use_standard_env_and_cors(monkeypatch) -> None:
    monkeypatch.setenv("USER_POOL_CLIENT_ID", "test-client")
    mock_cognito = MagicMock()

    with patch("boto3.client", return_value=mock_cognito):
        r1 = ResendCode.lambda_handler({"httpMethod": "POST", "body": json.dumps({"email": "a@b.test"})}, None)
        r2 = ForgotPassword.lambda_handler({"httpMethod": "POST", "body": json.dumps({"username": "a@b.test"})}, None)
        r3 = ConfirmPassword.lambda_handler(
            {"httpMethod": "POST", "body": json.dumps({"username": "a@b.test", "code": "123456", "new_password": "Strong!Password1"})},
            None,
        )
        r4 = Logout.lambda_handler({"httpMethod": "POST", "body": json.dumps({"access_token": "tok"})}, None)

    for res in (r1, r2, r3, r4):
        assert res["statusCode"] == 200
        assert res["headers"]["Access-Control-Allow-Origin"] == "https://app.example.com"

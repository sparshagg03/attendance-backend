"""Shared test helpers: moto table setup, test tokens and handler event builders."""

import importlib
import json

import boto3
import jwt

TABLE_NAME = "attendance-test"
LOCAL_ORIGIN = "http://localhost:4200"
S3_ORIGIN = "http://attendance-ui.s3-website.ap-south-1.amazonaws.com"
ALLOWED_ORIGINS = f"{LOCAL_ORIGIN},{S3_ORIGIN}"

# 2026-12-03 09:00:00 IST == 2026-12-03 03:30:00 UTC
AUTH_TIME = 1796268600
AUTH_TIME_IST = "2026-12-03T09:00:00+05:30"

_UNSET = object()


def create_table():
    client = boto3.client("dynamodb", region_name="ap-south-1")
    client.create_table(
        TableName=TABLE_NAME,
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[
            {"AttributeName": "userId", "AttributeType": "S"},
            {"AttributeName": "date", "AttributeType": "S"},
        ],
        KeySchema=[
            {"AttributeName": "userId", "KeyType": "HASH"},
            {"AttributeName": "date", "KeyType": "RANGE"},
        ],
    )
    return boto3.resource("dynamodb", region_name="ap-south-1").Table(TABLE_NAME)


def load(module_name, monkeypatch, allowed_origins=ALLOWED_ORIGINS):
    """(Re)import a handler module so module-level env vars and boto3 resources bind to moto."""
    monkeypatch.setenv("TABLE_NAME", TABLE_NAME)
    if allowed_origins is None:
        monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)
    else:
        monkeypatch.setenv("ALLOWED_ORIGINS", allowed_origins)
    module = importlib.import_module(module_name)
    return importlib.reload(module)


def make_token(sub="user-a", auth_time=AUTH_TIME, **extra):
    """An access-token-shaped JWT. sub/auth_time=None omits the claim.

    Signed with a throwaway HS256 key: the Lambdas do not verify signatures
    (the authorizer does), they only decode."""
    claims = {"sub": sub, "auth_time": auth_time, "token_use": "access", **extra}
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, "test-secret-not-used-for-verification-0123456789")


def api_event(
    token=_UNSET,
    origin=LOCAL_ORIGIN,
    body=None,
    query=None,
    headers=None,
    source_ip="203.0.113.7",
):
    if headers is None:
        headers = {"user-agent": "pytest-agent/1.0"}
        if origin is not None:
            headers["Origin"] = origin
        tok = make_token() if token is _UNSET else token
        if tok is not None:
            headers["Authorization"] = f"Bearer {tok}"
    return {
        "body": body,
        "isBase64Encoded": False,
        "headers": headers,
        "queryStringParameters": query,
        "requestContext": {
            "authorizer": {"principalId": "from-authorizer"},
            "identity": {"sourceIp": source_ip},
        },
    }


def body_of(response):
    return json.loads(response["body"])


def assert_cors_allowed(response, origin):
    assert response["headers"]["Vary"] == "Origin"
    assert response["headers"]["Access-Control-Allow-Origin"] == origin


def assert_cors_denied(response):
    assert response["headers"]["Vary"] == "Origin"
    assert "Access-Control-Allow-Origin" not in response["headers"]
    assert "*" not in response["headers"].values()

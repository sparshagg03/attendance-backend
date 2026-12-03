"""GET /attendance/history - the caller's attendance history (IST), newest first.

userId comes from the token "sub" (decoded; the teammate's authorizer already
verified it). Optional ?days=N (1-366, default 30) limits the window.
Each item: {date, signInAt, markedAt}.
"""

import json
import os
from datetime import datetime, timedelta, timezone

import boto3
import jwt
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

IST = timezone(timedelta(hours=5, minutes=30))
TABLE_NAME = os.environ.get("TABLE_NAME", "")
DEFAULT_DAYS = 30
MAX_DAYS = 366

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(TABLE_NAME)


# --- CORS (identical copy in every function; each has its own CodeUri) ---
# Exact-match allow-list. "*" and "null" are never honoured even if configured.
_FORBIDDEN_ORIGINS = frozenset({"*", "null"})


def _parse_origins(raw):
    parts = (p.strip() for p in (raw or "").split(","))
    return frozenset(p for p in parts if p and p not in _FORBIDDEN_ORIGINS)


ALLOWED_ORIGINS = _parse_origins(os.environ.get("ALLOWED_ORIGINS"))


def _request_origin(event):
    headers = event.get("headers") if isinstance(event, dict) else None
    if not isinstance(headers, dict):
        return None
    values = [v for k, v in headers.items() if isinstance(k, str) and k.lower() == "origin"]
    # Non-string, or several differing Origin headers (ambiguous): treat as absent.
    if not values or not all(isinstance(v, str) for v in values):
        return None
    if len(set(values)) != 1:
        return None
    return values[0]


def cors_headers(event):
    headers = {"Vary": "Origin"}
    origin = _request_origin(event)
    if origin is not None and origin in ALLOWED_ORIGINS:
        headers["Access-Control-Allow-Origin"] = origin
    return headers


# --- Token claims (identical copy in mark_attendance and get_history) ---
def _header(event, name):
    headers = event.get("headers") if isinstance(event, dict) else None
    if not isinstance(headers, dict):
        return None
    lname = name.lower()
    for key, value in headers.items():
        if isinstance(key, str) and key.lower() == lname:
            return value
    return None


def _token_claims(event):
    """Decode the (already authorizer-verified) access token. Returns claims or None.

    The token itself is never logged.
    """
    header = _header(event, "Authorization")
    if not isinstance(header, str):
        return None
    parts = header.split(" ")
    if len(parts) != 2 or parts[0] != "Bearer" or not parts[1]:
        return None
    try:
        claims = jwt.decode(parts[1], options={"verify_signature": False})
    except jwt.PyJWTError:
        return None
    if not isinstance(claims, dict):
        return None
    sub = claims.get("sub")
    auth_time = claims.get("auth_time")
    if not isinstance(sub, str) or not sub:
        return None
    if isinstance(auth_time, bool) or not isinstance(auth_time, int) or auth_time <= 0:
        return None
    return claims


def _log(level, message, **fields):
    print(json.dumps({"level": level, "message": message, "function": "get_history", **fields}))


def resp(event, code, body):
    return {
        "statusCode": code,
        "headers": {"Content-Type": "application/json", **cors_headers(event)},
        "body": json.dumps(body),
    }


def _now():
    return datetime.now(IST)


def _days(event):
    """Return the requested window in days, or None if the value is invalid."""
    raw = (event.get("queryStringParameters") or {}).get("days")
    if raw is None:
        return DEFAULT_DAYS
    if not isinstance(raw, str) or not raw.isdigit():
        return None
    value = int(raw)
    return value if 1 <= value <= MAX_DAYS else None


def handler(event, context):
    claims = _token_claims(event)
    if claims is None:
        _log("WARN", "missing or undecodable token")
        return resp(event, 401, {"message": "Unauthorized"})
    sub = claims["sub"]

    days = _days(event)
    if days is None:
        return resp(event, 400, {"message": f"days must be 1-{MAX_DAYS}"})

    cutoff = (_now().astimezone(IST).date() - timedelta(days=days)).isoformat()
    kwargs = {
        "KeyConditionExpression": Key("userId").eq(sub) & Key("date").gte(cutoff),
        "ScanIndexForward": False,
    }
    items = []
    try:
        while True:
            page = table.query(**kwargs)
            items.extend(page.get("Items", []))
            last = page.get("LastEvaluatedKey")
            if not last:
                break
            kwargs["ExclusiveStartKey"] = last
    except ClientError as exc:
        _log(
            "ERROR",
            "query failed",
            sub=sub,
            error=exc.response.get("Error", {}).get("Code"),
        )
        return resp(event, 500, {"message": "Internal error"})

    out = [
        {
            "date": i["date"],
            "signInAt": i.get("signInAt"),
            "markedAt": i.get("markedAt"),
        }
        for i in items
    ]
    _log("INFO", "listed history", sub=sub, count=len(out), days=days)
    return resp(event, 200, {"items": out})

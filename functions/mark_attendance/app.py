"""POST /attendance - mark the caller present for today (IST).

Runs behind the API Gateway + Lambda authorizer in the teammate's account. The
authorizer has already verified the Cognito access token, and this function's
resource policy only lets that API invoke it, so the token is decoded here
without re-checking the signature.

- userId    = token "sub" (a user can only mark their own attendance).
- signInAt  = token "auth_time" (when the user signed in), shown in IST.
- markedAt  = server time now, IST (+05:30). Nothing is read from the body.
- One record per user per day via a ConditionExpression (no read-then-write).
"""

import json
import os
from datetime import datetime, timedelta, timezone

import boto3
import jwt
from botocore.exceptions import ClientError

IST = timezone(timedelta(hours=5, minutes=30))
TABLE_NAME = os.environ.get("TABLE_NAME", "")
MAX_USER_AGENT = 512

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
    print(
        json.dumps(
            {
                "level": level,
                "message": message,
                "function": "mark_attendance",
                **fields,
            }
        )
    )


def resp(event, code, body):
    return {
        "statusCode": code,
        "headers": {"Content-Type": "application/json", **cors_headers(event)},
        "body": json.dumps(body),
    }


def _now():
    return datetime.now(IST)


def handler(event, context):
    claims = _token_claims(event)
    if claims is None:
        _log("WARN", "missing or undecodable token")
        return resp(event, 401, {"message": "Unauthorized"})

    sub = claims["sub"]
    sign_in_at = datetime.fromtimestamp(claims["auth_time"], IST).isoformat(timespec="seconds")

    # Server time only; the request body is ignored entirely.
    now = _now().astimezone(IST)
    date = now.strftime("%Y-%m-%d")
    marked_at = now.isoformat(timespec="seconds")
    source_ip = ((event.get("requestContext") or {}).get("identity") or {}).get(
        "sourceIp"
    ) or "unknown"
    user_agent = str(_header(event, "User-Agent") or "unknown")[:MAX_USER_AGENT]

    try:
        table.put_item(
            Item={
                "userId": sub,
                "date": date,
                "signInAt": sign_in_at,
                "markedAt": marked_at,
                "sourceIp": source_ip,
                "userAgent": user_agent,
            },
            ConditionExpression="attribute_not_exists(userId)",
        )
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code == "ConditionalCheckFailedException":
            _log("INFO", "already marked", sub=sub, date=date)
            return resp(event, 409, {"message": "Already marked today"})
        _log("ERROR", "put_item failed", sub=sub, error=code)
        return resp(event, 500, {"message": "Internal error"})

    _log(
        "INFO",
        "attendance marked",
        sub=sub,
        date=date,
        signInAt=sign_in_at,
        markedAt=marked_at,
    )
    return resp(event, 201, {"date": date, "signInAt": sign_in_at, "markedAt": marked_at})

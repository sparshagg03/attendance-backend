"""OPTIONS /attendance and OPTIONS /attendance/history - CORS preflight (no authorizer).

Checklist #11: only exact origins from ALLOWED_ORIGINS are echoed, never "*".
An unknown or missing Origin gets 204 with only Vary, so the browser blocks the call.
No AWS calls, no identity.
"""

import json
import os

ALLOW_METHODS = "GET,POST,OPTIONS"
ALLOW_HEADERS = "Authorization,Content-Type"
MAX_AGE = "600"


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


def _log(level, message, **fields):
    print(json.dumps({"level": level, "message": message, "function": "cors_preflight", **fields}))


def handler(event, context):
    headers = cors_headers(event)
    allowed = "Access-Control-Allow-Origin" in headers
    if allowed:
        headers["Access-Control-Allow-Methods"] = ALLOW_METHODS
        headers["Access-Control-Allow-Headers"] = ALLOW_HEADERS
        headers["Access-Control-Max-Age"] = MAX_AGE
    # Truncate so a hostile Origin value cannot bloat the log line.
    origin = _request_origin(event)
    _log(
        "INFO" if allowed else "WARN",
        "cors preflight",
        origin=origin[:256] if origin is not None else None,
        allowed=allowed,
    )
    return {"statusCode": 204, "headers": headers, "body": ""}

"""POST /attendance: identity and sign-in time from the token, IST server time,
one record per user per day."""

from datetime import UTC, datetime, timedelta, timezone

import pytest
from botocore.exceptions import ClientError
from helpers import (
    AUTH_TIME_IST,
    LOCAL_ORIGIN,
    api_event,
    assert_cors_allowed,
    body_of,
    create_table,
    load,
    make_token,
)
from moto import mock_aws

IST = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture
def env(monkeypatch):
    with mock_aws():
        table = create_table()
        module = load("mark_attendance.app", monkeypatch)
        yield module, table


def freeze(module, monkeypatch, dt):
    monkeypatch.setattr(module, "_now", lambda: dt)


def test_marks_with_sub_and_sign_in_time_from_token(env, monkeypatch):
    module, table = env
    freeze(module, monkeypatch, datetime(2026, 12, 3, 9, 45, 12, tzinfo=IST))
    r = module.handler(api_event(), None)
    assert r["statusCode"] == 201
    assert body_of(r) == {
        "date": "2026-12-03",
        "signInAt": AUTH_TIME_IST,
        "markedAt": "2026-12-03T09:45:12+05:30",
    }
    assert r["headers"]["Content-Type"] == "application/json"
    assert_cors_allowed(r, LOCAL_ORIGIN)
    item = table.get_item(Key={"userId": "user-a", "date": "2026-12-03"})["Item"]
    assert item["signInAt"] == AUTH_TIME_IST
    assert item["markedAt"] == "2026-12-03T09:45:12+05:30"
    assert item["sourceIp"] == "203.0.113.7"
    assert item["userAgent"] == "pytest-agent/1.0"


def test_second_mark_same_day_is_409_and_keeps_first(env, monkeypatch):
    module, table = env
    freeze(module, monkeypatch, datetime(2026, 12, 3, 9, 0, tzinfo=IST))
    assert module.handler(api_event(), None)["statusCode"] == 201
    freeze(module, monkeypatch, datetime(2026, 12, 3, 23, 59, tzinfo=IST))
    r = module.handler(api_event(), None)
    assert r["statusCode"] == 409
    assert body_of(r) == {"message": "Already marked today"}
    item = table.get_item(Key={"userId": "user-a", "date": "2026-12-03"})["Item"]
    assert item["markedAt"] == "2026-12-03T09:00:00+05:30"


def test_next_ist_day_allowed(env, monkeypatch):
    module, _ = env
    freeze(module, monkeypatch, datetime(2026, 12, 3, 23, 59, tzinfo=IST))
    assert module.handler(api_event(), None)["statusCode"] == 201
    freeze(module, monkeypatch, datetime(2026, 12, 4, 0, 0, tzinfo=IST))
    assert module.handler(api_event(), None)["statusCode"] == 201


def test_date_uses_ist_not_utc(env, monkeypatch):
    module, _ = env
    # 18:30 UTC on Dec 3 is 00:00 IST on Dec 4.
    freeze(module, monkeypatch, datetime(2026, 12, 3, 18, 30, tzinfo=UTC))
    r = module.handler(api_event(), None)
    assert body_of(r)["date"] == "2026-12-04"
    assert body_of(r)["markedAt"] == "2026-12-04T00:00:00+05:30"


def test_different_users_same_day(env, monkeypatch):
    module, _ = env
    assert module.handler(api_event(token=make_token("user-a")), None)["statusCode"] == 201
    assert module.handler(api_event(token=make_token("user-b")), None)["statusCode"] == 201


def test_body_cannot_choose_user_or_time(env, monkeypatch):
    module, table = env
    freeze(module, monkeypatch, datetime(2026, 12, 3, 10, 0, tzinfo=IST))
    body = '{"userId": "victim", "date": "2020-01-01", "markedAt": "x", "signInAt": "y"}'
    r = module.handler(api_event(body=body), None)
    assert r["statusCode"] == 201
    assert body_of(r)["signInAt"] == AUTH_TIME_IST
    assert table.get_item(Key={"userId": "user-a", "date": "2026-12-03"}).get("Item")
    assert "Item" not in table.get_item(Key={"userId": "victim", "date": "2020-01-01"})


def test_authorizer_context_is_not_identity(env):
    module, table = env
    ev = api_event()
    ev["requestContext"]["authorizer"] = {"sub": "someone-else"}
    assert module.handler(ev, None)["statusCode"] == 201
    assert table.scan()["Items"][0]["userId"] == "user-a"


@pytest.mark.parametrize(
    "header",
    [
        None,
        "",
        "Bearer",
        "Bearer ",
        "Basic abc",
        "bearer " + make_token(),
        "Bearer not-a-jwt",
        "Bearer a.b.c",
        "Bearer " + make_token(sub=None),
        "Bearer " + make_token(sub=""),
        "Bearer " + make_token(sub=123),
        "Bearer " + make_token(auth_time=None),
        "Bearer " + make_token(auth_time="1796268600"),
        "Bearer " + make_token(auth_time=True),
        "Bearer " + make_token(auth_time=0),
        "Bearer " + make_token(auth_time=1.5),
    ],
)
def test_bad_or_missing_token_is_401(env, header):
    module, table = env
    ev = api_event(token=None)
    if header is not None:
        ev["headers"]["Authorization"] = header
    r = module.handler(ev, None)
    assert r["statusCode"] == 401
    assert table.scan()["Items"] == []


@pytest.mark.parametrize("key", ["authorization", "AUTHORIZATION", "Authorization"])
def test_authorization_header_case_insensitive(env, key):
    module, _ = env
    ev = api_event(token=None)
    ev["headers"][key] = "Bearer " + make_token()
    assert module.handler(ev, None)["statusCode"] == 201


def test_headers_none_is_401(env):
    module, _ = env
    assert module.handler(api_event(headers={}), None)["statusCode"] == 401
    ev = api_event()
    ev["headers"] = None
    assert module.handler(ev, None)["statusCode"] == 401


def test_token_not_logged(env, capsys):
    module, _ = env
    tok = make_token()
    module.handler(api_event(token=tok), None)
    module.handler(api_event(token=tok), None)
    assert tok not in capsys.readouterr().out


def test_user_agent_truncated_and_defaults(env):
    module, table = env
    ev = api_event()
    ev["headers"]["user-agent"] = "x" * 2000
    ev["requestContext"] = {}
    assert module.handler(ev, None)["statusCode"] == 201
    item = table.scan()["Items"][0]
    assert len(item["userAgent"]) == 512
    assert item["sourceIp"] == "unknown"


def test_dynamo_error_is_500(env, monkeypatch):
    module, _ = env

    def boom(**kwargs):
        raise ClientError({"Error": {"Code": "ProvisionedThroughputExceededException"}}, "PutItem")

    monkeypatch.setattr(module.table, "put_item", boom)
    r = module.handler(api_event(), None)
    assert r["statusCode"] == 500
    assert body_of(r) == {"message": "Internal error"}

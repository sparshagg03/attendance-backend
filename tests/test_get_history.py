"""GET /attendance/history: only the token owner's rows, newest first, IST window."""

from datetime import datetime, timedelta, timezone

import pytest
from botocore.exceptions import ClientError
from helpers import api_event, body_of, create_table, load, make_token
from moto import mock_aws

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 12, 3, 10, 0, tzinfo=IST)


@pytest.fixture
def env(monkeypatch):
    with mock_aws():
        table = create_table()
        module = load("get_history.app", monkeypatch)
        monkeypatch.setattr(module, "_now", lambda: NOW)
        yield module, table


def put(table, user, date, sign_in="2026-01-01T09:00:00+05:30", marked="2026-01-01T09:05:00+05:30"):
    table.put_item(
        Item={
            "userId": user,
            "date": date,
            "signInAt": sign_in,
            "markedAt": marked,
            "sourceIp": "1.2.3.4",
            "userAgent": "ua",
        }
    )


def test_returns_own_history_newest_first(env):
    module, table = env
    put(table, "user-a", "2026-12-01", "2026-12-01T09:00:00+05:30", "2026-12-01T09:10:00+05:30")
    put(table, "user-a", "2026-12-03", "2026-12-03T08:55:00+05:30", "2026-12-03T09:01:00+05:30")
    put(table, "user-b", "2026-12-02")
    r = module.handler(api_event(), None)
    assert r["statusCode"] == 200
    assert body_of(r) == {
        "items": [
            {
                "date": "2026-12-03",
                "signInAt": "2026-12-03T08:55:00+05:30",
                "markedAt": "2026-12-03T09:01:00+05:30",
            },
            {
                "date": "2026-12-01",
                "signInAt": "2026-12-01T09:00:00+05:30",
                "markedAt": "2026-12-01T09:10:00+05:30",
            },
        ]
    }


def test_does_not_leak_ip_or_user_agent(env):
    module, table = env
    put(table, "user-a", "2026-12-03")
    item = body_of(module.handler(api_event(), None))["items"][0]
    assert set(item) == {"date", "signInAt", "markedAt"}


def test_other_user_sees_only_theirs(env):
    module, table = env
    put(table, "user-a", "2026-12-03")
    r = module.handler(api_event(token=make_token("user-b")), None)
    assert body_of(r) == {"items": []}


def test_query_param_cannot_pick_user(env):
    module, table = env
    put(table, "victim", "2026-12-03")
    r = module.handler(api_event(query={"userId": "victim"}), None)
    assert body_of(r) == {"items": []}


def test_default_window_is_30_days(env):
    module, table = env
    put(table, "user-a", "2026-11-03")  # exactly 30 days back: included
    put(table, "user-a", "2026-11-02")  # 31 days back: excluded
    dates = [i["date"] for i in body_of(module.handler(api_event(), None))["items"]]
    assert dates == ["2026-11-03"]


def test_days_param(env):
    module, table = env
    put(table, "user-a", "2026-06-01")
    r = module.handler(api_event(query={"days": "366"}), None)
    assert [i["date"] for i in body_of(r)["items"]] == ["2026-06-01"]


@pytest.mark.parametrize("days", ["0", "367", "-1", "abc", "1.5", "", " 5"])
def test_bad_days_is_400(env, days):
    module, _ = env
    r = module.handler(api_event(query={"days": days}), None)
    assert r["statusCode"] == 400


def test_old_rows_without_sign_in_time(env):
    module, table = env
    table.put_item(Item={"userId": "user-a", "date": "2026-12-02", "markedAt": "m"})
    assert body_of(module.handler(api_event(), None))["items"] == [
        {"date": "2026-12-02", "signInAt": None, "markedAt": "m"}
    ]


def test_paginates(env, monkeypatch):
    module, _ = env
    pages = [
        {"Items": [{"date": "2026-12-03", "markedAt": "a"}], "LastEvaluatedKey": {"k": 1}},
        {"Items": [{"date": "2026-12-02", "markedAt": "b"}]},
    ]
    calls = []

    def fake_query(**kwargs):
        calls.append(kwargs)
        return pages[len(calls) - 1]

    monkeypatch.setattr(module.table, "query", fake_query)
    r = module.handler(api_event(), None)
    assert [i["date"] for i in body_of(r)["items"]] == ["2026-12-03", "2026-12-02"]
    assert calls[1]["ExclusiveStartKey"] == {"k": 1}


@pytest.mark.parametrize(
    "token", [None, "garbage", make_token(sub=None), make_token(auth_time=None)]
)
def test_bad_token_is_401(env, token):
    module, _ = env
    assert module.handler(api_event(token=token), None)["statusCode"] == 401


def test_dynamo_error_is_500(env, monkeypatch):
    module, _ = env

    def boom(**kwargs):
        raise ClientError({"Error": {"Code": "InternalServerError"}}, "Query")

    monkeypatch.setattr(module.table, "query", boom)
    assert module.handler(api_event(), None)["statusCode"] == 500

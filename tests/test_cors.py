"""CORS from an exact allow-list (ALLOWED_ORIGINS), never "*", on every function."""

import pytest
from helpers import (
    LOCAL_ORIGIN,
    S3_ORIGIN,
    api_event,
    assert_cors_allowed,
    assert_cors_denied,
    create_table,
    load,
)
from moto import mock_aws

API_MODULES = ["mark_attendance.app", "get_history.app"]
ALL_MODULES = API_MODULES + ["cors_preflight.app"]

ALLOWED = [LOCAL_ORIGIN, S3_ORIGIN]
DENIED = [
    "http://evil.example",
    "http://localhost:4201",
    "http://localhost:4200/",
    "HTTP://LOCALHOST:4200",
    "http://localhost:4200.evil.example",
    "https://localhost:4200",
    " http://localhost:4200",
    "http://localhost:4200,http://evil.example",
    "null",
    "*",
    "",
]


@pytest.fixture
def loader(monkeypatch):
    with mock_aws():
        create_table()
        yield (
            lambda name, origins="__default__": (
                load(name, monkeypatch)
                if origins == "__default__"
                else load(name, monkeypatch, origins)
            )
        )


@pytest.mark.parametrize("module_name", API_MODULES)
@pytest.mark.parametrize("origin", ALLOWED)
@pytest.mark.parametrize("token", ["ok", None], ids=["success", "401"])
def test_allowed_origin_echoed_on_success_and_error(loader, module_name, origin, token):
    module = loader(module_name)
    ev = api_event(origin=origin) if token else api_event(origin=origin, token=None)
    r = module.handler(ev, None)
    assert r["statusCode"] in ((200, 201) if token else (401,))
    assert_cors_allowed(r, origin)


@pytest.mark.parametrize("module_name", API_MODULES)
@pytest.mark.parametrize("origin", DENIED)
def test_unknown_origin_not_echoed(loader, module_name, origin):
    module = loader(module_name)
    r = module.handler(api_event(origin=origin), None)
    assert r["statusCode"] in (200, 201)  # CORS never changes the business outcome
    assert_cors_denied(r)


@pytest.mark.parametrize("module_name", ALL_MODULES)
def test_missing_origin(loader, module_name):
    module = loader(module_name)
    assert_cors_denied(module.handler(api_event(origin=None), None))


@pytest.mark.parametrize("module_name", ALL_MODULES)
def test_star_and_null_never_honoured_even_if_configured(loader, module_name):
    module = loader(module_name, "*,null")
    for origin in ("*", "null", LOCAL_ORIGIN):
        assert_cors_denied(module.handler(api_event(origin=origin), None))


@pytest.mark.parametrize("module_name", ALL_MODULES)
def test_unset_allow_list_denies_all(loader, module_name):
    module = loader(module_name, None)
    assert_cors_denied(module.handler(api_event(origin=LOCAL_ORIGIN), None))


@pytest.mark.parametrize("module_name", ALL_MODULES)
def test_conflicting_origin_headers_treated_as_absent(loader, module_name):
    module = loader(module_name)
    ev = api_event(origin=LOCAL_ORIGIN)
    ev["headers"]["origin"] = "http://evil.example"
    assert_cors_denied(module.handler(ev, None))


# --- cors_preflight -----------------------------------------------------------


@pytest.mark.parametrize("origin", ALLOWED)
def test_preflight_allowed(loader, origin):
    module = loader("cors_preflight.app")
    r = module.handler({"headers": {"Origin": origin}}, None)
    assert r["statusCode"] == 204
    assert_cors_allowed(r, origin)
    assert r["headers"]["Access-Control-Allow-Methods"] == "GET,POST,OPTIONS"
    assert r["headers"]["Access-Control-Allow-Headers"] == "Authorization,Content-Type"
    assert r["headers"]["Access-Control-Max-Age"] == "600"
    assert r["body"] == ""


@pytest.mark.parametrize("origin", DENIED)
def test_preflight_denied(loader, origin):
    module = loader("cors_preflight.app")
    r = module.handler({"headers": {"Origin": origin}}, None)
    assert r["statusCode"] == 204
    assert_cors_denied(r)
    assert "Access-Control-Allow-Methods" not in r["headers"]


@pytest.mark.parametrize("event", [{}, {"headers": None}, {"headers": {}}, None])
def test_preflight_odd_events(loader, event):
    module = loader("cors_preflight.app")
    assert_cors_denied(module.handler(event, None))

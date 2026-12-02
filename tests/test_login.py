"""Password login, automatic re-login, app builds and the country list."""

from __future__ import annotations

import pytest

import api.client as client_mod
from api import Country, HomerunApiError, HomerunAuthError, HomerunClient, LoginAccount
from api.const import (
    APP_API_URL,
    BUILD_CN,
    BUILD_INTL,
    COUNTRIES_PATH,
    build_for_region,
)
from api.signing import app_api_signature, hash_password, sign
from conftest import FakeSession

US = "https://usapi.homerunsmart.com"
OK = {"code": "200", "msg": "", "data": {"list": []}}


def url(path: str) -> str:
    return US + path


def email_login() -> LoginAccount:
    return LoginAccount(
        kind="email",
        account="cat@example.com",
        password_hash=hash_password("hunter2"),
        country_code="USA",
        region="America",
        area_code="+1",
    )


@pytest.fixture
def m():
    return FakeSession()


@pytest.fixture
def tokens():
    return []


@pytest.fixture
def client(m, tokens):
    return HomerunClient(
        m,
        "old-token",
        base_url=US,
        build=BUILD_INTL,
        client_device_id="dev",
        account=email_login(),
        on_token=tokens.append,
    )


def test_build_for_region():
    assert build_for_region("cn") is BUILD_CN
    assert build_for_region(None) is BUILD_CN
    for region in ("us", "eu", "sgp", "ind", "sa"):
        assert build_for_region(region) is BUILD_INTL
    assert BUILD_INTL.sign_secret != BUILD_CN.sign_secret


async def test_international_build_signs_with_its_secret(client, m):
    m.add(url("/app/v1/family/list"), OK)
    await client.families()
    [(body, headers)] = m.sent(url("/app/v1/family/list"))
    assert body["sign"] == sign(body["data"], body["timestamp"], BUILD_INTL.sign_secret)
    assert headers["X-Application-Id"] == BUILD_INTL.application_id
    assert headers["X-Client-App-Version"] == BUILD_INTL.version


async def test_email_login_payload(client, m, tokens):
    m.add(url("/app/v1/login/emailPassword"), {"code": "200", "data": {"token": "HM-P-new"}})
    assert await client.login(email_login()) == "HM-P-new"
    [(body, headers)] = m.sent(url("/app/v1/login/emailPassword"))
    data = body["data"]
    assert data["email"] == "cat@example.com"
    assert data["countryCode"] == "USA"
    assert data["region"] == "America"
    assert data["appId"] == BUILD_INTL.app_id
    assert data["password"] == hash_password("hunter2")
    assert "hunter2" not in str(body)
    assert "areaCode" not in data and "phone" not in data
    assert data["deviceId"] == "dev"
    assert client.token == "HM-P-new"
    assert tokens == ["HM-P-new"]


async def test_phone_login_payload(m):
    c = HomerunClient(m, None, base_url=US, build=BUILD_INTL)
    login = LoginAccount("phone", "5551234567", "abc", "USA", "America", "+1")
    m.add(url("/app/v1/login/phonePassword"), {"code": "200", "data": {"token": "t"}})
    await c.login(login)
    [(body, _)] = m.sent(url("/app/v1/login/phonePassword"))
    assert body["data"]["phone"] == "5551234567"
    assert body["data"]["areaCode"] == "+1"
    assert "email" not in body["data"]


async def test_rejected_login_is_auth_error(client, m):
    m.add(url("/app/v1/login/emailPassword"), {"code": "1005", "msg": "Incorrect password"})
    with pytest.raises(HomerunAuthError):
        await client.login(email_login())


async def test_rejected_token_logs_in_again_and_retries(client, m, tokens):
    m.add(url("/app/v1/family/list"), {"code": "4001", "msg": "kicked"})
    m.add(url("/app/v1/login/emailPassword"), {"code": "200", "data": {"token": "HM-P-new"}})
    m.add(url("/app/v1/family/list"), {"code": "200", "data": {"list": [{"id": 7}]}})
    assert await client.families() == [{"id": 7}]
    first, retry = m.sent(url("/app/v1/family/list"))
    assert first[1]["x-token"] == "old-token"
    assert retry[1]["x-token"] == "HM-P-new"
    assert tokens == ["HM-P-new"]


async def test_relogin_is_throttled_and_not_an_auth_error(client, m, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(client_mod.time, "monotonic", lambda: now[0])
    m.add(url("/app/v1/family/list"), {"code": "4001"})
    m.add(url("/app/v1/login/emailPassword"), {"code": "200", "data": {"token": "a"}})
    m.add(url("/app/v1/family/list"), OK)
    await client.families()

    # The phone app takes the session back a minute later: do not fight over it.
    now[0] += 60
    m.add(url("/app/v1/family/list"), {"code": "4001"})
    with pytest.raises(HomerunApiError) as err:
        await client.families()
    assert not isinstance(err.value, HomerunAuthError)

    # Once the interval has passed it logs in again.
    now[0] += client_mod.RELOGIN_MIN_INTERVAL
    m.add(url("/app/v1/family/list"), {"code": "4001"})
    m.add(url("/app/v1/login/emailPassword"), {"code": "200", "data": {"token": "b"}})
    m.add(url("/app/v1/family/list"), OK)
    await client.families()
    assert client.token == "b"


async def test_relogin_with_wrong_password_is_auth_error(client, m):
    m.add(url("/app/v1/family/list"), {"code": "4001"})
    m.add(url("/app/v1/login/emailPassword"), {"code": "1005", "msg": "Incorrect password"})
    with pytest.raises(HomerunAuthError):
        await client.families()


async def test_token_only_client_does_not_log_in(m):
    c = HomerunClient(m, "tok", base_url=US, build=BUILD_INTL)
    m.add(url("/app/v1/family/list"), {"code": "4001"})
    with pytest.raises(HomerunAuthError):
        await c.families()
    assert not m.sent(url("/app/v1/login/emailPassword"))


async def test_countries(m):
    c = HomerunClient(m, None, client_device_id="dev")
    rows = [
        {
            "country": "USA",
            "country_code": "USA",
            "country_name": "United States",
            "api_domain": "https://usapi.homerunsmart.com/",
            "app_domain": "https://us-app.homerunsmartapi.com",
            "area_code": "+1",
            "run_env": "us",
            "region": "America",
        },
        {"country": "Nowhere"},
    ]
    m.add(APP_API_URL + COUNTRIES_PATH, {"data": rows})
    assert await c.countries() == [
        Country("USA", "United States", "America", "us", "https://usapi.homerunsmart.com", "+1")
    ]
    [(_, _, headers)] = [call for call in m.calls if call[0] == APP_API_URL + COUNTRIES_PATH]
    expected = app_api_signature(
        BUILD_INTL.sign_secret,
        "GET",
        COUNTRIES_PATH,
        headers["X-Sign-Timestamp"],
        headers["X-Sign-Nonce"],
    )
    assert headers["X-Signature"] == expected
    assert headers["X-Application-Id"] == BUILD_INTL.application_id
    assert "x-token" not in headers


def test_login_account_round_trip():
    login = email_login()
    assert LoginAccount.from_dict(login.to_dict()) == login
    assert LoginAccount.from_dict(None) is None
    assert LoginAccount.from_dict({"account": "a"}) is None
    assert LoginAccount.from_dict({**login.to_dict(), "kind": "sms"}) is None
    assert "hunter2" not in str(login.to_dict())

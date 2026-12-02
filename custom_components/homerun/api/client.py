"""Async client of the legacy homerun API (api.homerunsmart.com).

The CS106 has an EZVIZ Wi-Fi module; the app never talks to EZVIZ for control.
It sends signed POSTs to homerun, and /app/v1/devices/control relays them to the
EZVIZ "otap" property/action API.
"""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import string
import time
import uuid
from collections.abc import Callable
from datetime import date, datetime
from typing import Any

import aiohttp

from .const import (
    APP_API_URL,
    BASE_URL_CN,
    BUILD_CN,
    BUILD_INTL,
    CLEAN_DELAY_RANGE,
    CATEG_LITTER_BOX,
    CATEGORY_GLOBAL,
    CODE_AUTH_INVALID,
    CODE_OK,
    COUNTRIES_PATH,
    DOMAIN_CUSTOM,
    OTAP_ACTION,
    OTAP_PROP,
    AppBuild,
)
from .exceptions import HomerunApiError, HomerunAuthError, HomerunConnectionError
from .models import AutoClean, Country, Device, LoginAccount, NightMode, ToiletVisit, parse_dt
from .signing import app_api_signature, build_body

_LOGGER = logging.getLogger(__name__)
TIMEOUT = aiohttp.ClientTimeout(total=20)

# A rejected token is replaced by a fresh login at most this often. Logging in ends the
# session of the phone app; if the app logs straight back in, the two would otherwise
# take turns kicking each other out on every request.
RELOGIN_MIN_INTERVAL = 300.0


def _client_device_id() -> str:
    """Same shape as the app's generateUniqueId(): 8 random chars + unix seconds."""
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(8)) + str(int(time.time()))


class HomerunClient:
    """One account.

    Works with a token taken from the app, or with a stored login (`account`): then a
    token the cloud rejects (code 4001) is replaced by a fresh login and the request is
    retried once. `on_token` is told about every new token so it can be saved.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        token: str | None = None,
        *,
        base_url: str = BASE_URL_CN,
        build: AppBuild = BUILD_CN,
        lang: str = "EN",
        time_zone: str = "UTC",
        client_device_id: str | None = None,
        account: LoginAccount | None = None,
        on_token: Callable[[str], None] | None = None,
    ) -> None:
        self._session = session
        self._token = token
        self._base_url = base_url.rstrip("/")
        self._build = build
        self._lang = lang
        self._time_zone = time_zone
        self._client_device_id = client_device_id or _client_device_id()
        self._account = account
        self._on_token = on_token
        self._login_lock = asyncio.Lock()
        self._last_login: float | None = None

    @property
    def token(self) -> str | None:
        return self._token

    @property
    def can_relogin(self) -> bool:
        return self._account is not None

    def _headers(self, ts: str) -> dict[str, str]:
        headers = {
            "x-lang": self._lang,
            "Accept-Language": self._lang,
            "Content-Type": "application/json",
            "X-Application-Id": self._build.application_id,
            "X-Client-Platform": "Android",
            "X-Client-App-Version": self._build.version,
            "X-Client-Device-Id": self._client_device_id,
            "X-Client-Time-Zone": self._time_zone,
            "X-Sign-Timestamp": ts,
        }
        if self._token:
            headers["x-token"] = self._token
        return headers

    async def request(self, path: str, data: dict[str, Any] | None = None) -> Any:
        """POST a signed request, return its `data`.

        With a stored login, a rejected token is renewed once and the request retried.
        """
        token = self._token
        try:
            return await self._request_once(path, data)
        except HomerunAuthError:
            if self._account is None:
                raise
        await self._relogin(rejected=token)
        return await self._request_once(path, data)

    async def _request_once(self, path: str, data: dict[str, Any] | None = None) -> Any:
        """POST a signed request, return its `data`. Never logs the token or the body."""
        ts = str(int(time.time()))
        body = build_body(data or {}, ts, self._build.sign_secret)
        try:
            async with self._session.post(
                self._base_url + path,
                data=json.dumps(body, separators=(",", ":"), ensure_ascii=False),
                headers=self._headers(ts),
                timeout=TIMEOUT,
            ) as resp:
                if resp.status >= 400:
                    raise HomerunConnectionError(f"{path}: HTTP {resp.status}")
                payload = await resp.json(content_type=None)
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            raise HomerunConnectionError(f"{path}: {type(err).__name__}") from err
        if not isinstance(payload, dict):
            raise HomerunConnectionError(f"{path}: unexpected answer")
        code = str(payload.get("code"))
        if code == CODE_AUTH_INVALID:
            raise HomerunAuthError(payload.get("msg") or "token rejected")
        if code != CODE_OK:
            raise HomerunApiError(code, str(payload.get("msg") or ""), path)
        _LOGGER.debug("%s ok", path)
        return payload.get("data")

    # --- Auth -------------------------------------------------------------------------

    async def login(self, account: LoginAccount) -> str:
        """Fresh password login (LoginByPwdActivity.loginApi). Ends the app's session.

        The cloud keeps one session per account, so the phone app is logged out.
        """
        data: dict[str, Any] = {
            "countryCode": account.country_code,
            "region": account.region,
            "langType": self._lang,
            "appId": self._build.app_id,
        }
        if account.kind == "phone":
            data["areaCode"] = account.area_code
            data["phone"] = account.account
            path = "/app/v1/login/phonePassword"
        else:
            data["email"] = account.account
            path = "/app/v1/login/emailPassword"
        data["password"] = account.password_hash
        data["deviceId"] = self._client_device_id
        data["model"] = "HomeAssistant"
        try:
            result = await self._request_once(path, data)
        except HomerunApiError as err:
            # Wrong password, unknown account etc. come back as business codes.
            raise HomerunAuthError(f"login rejected: {err.msg or err.code}") from err
        token = (result or {}).get("token") if isinstance(result, dict) else None
        if not token:
            raise HomerunAuthError("login returned no token")
        self._token = token
        self._last_login = time.monotonic()
        if self._on_token is not None:
            self._on_token(token)
        return token

    async def _relogin(self, *, rejected: str | None) -> None:
        """Replace a rejected token with a fresh login, once per RELOGIN_MIN_INTERVAL."""
        assert self._account is not None
        async with self._login_lock:
            if self._token != rejected:
                return  # another request already logged in meanwhile
            if (
                self._last_login is not None
                and time.monotonic() - self._last_login < RELOGIN_MIN_INTERVAL
            ):
                # Not an auth failure: the login works, someone else (the phone app) took
                # the session. Fail this refresh and log in again once the interval passed.
                raise HomerunApiError(
                    CODE_AUTH_INVALID, "session taken by another login, retrying later", "login"
                )
            _LOGGER.info("homerun token rejected, logging in again")
            await self.login(self._account)

    async def countries(self) -> list[Country]:
        """The country list of the app's login screen (newer app API, HMAC-signed)."""
        ts = str(int(time.time()))
        nonce = uuid.uuid4().hex[:16]
        build = BUILD_INTL
        headers = {
            "X-Application-Id": build.application_id,
            "X-Client-Platform": "Android",
            "X-Client-OS-Version": "14",
            "X-Client-App-Version": build.version,
            "X-Client-Device-Model": "HomeAssistant",
            "X-Client-Device-Brand": "HomeAssistant",
            "X-Client-Device-Id": self._client_device_id,
            "X-Client-Time-Zone": self._time_zone,
            "Accept-Language": self._lang,
            "Content-Type": "application/json",
            "X-Sign-Timestamp": ts,
            "X-Sign-Nonce": nonce,
            "X-Signature": app_api_signature(build.sign_secret, "GET", COUNTRIES_PATH, ts, nonce),
        }
        try:
            async with self._session.get(
                APP_API_URL + COUNTRIES_PATH, headers=headers, timeout=TIMEOUT
            ) as resp:
                if resp.status >= 400:
                    raise HomerunConnectionError(f"{COUNTRIES_PATH}: HTTP {resp.status}")
                payload = await resp.json(content_type=None)
        except (TimeoutError, aiohttp.ClientError, ValueError) as err:
            raise HomerunConnectionError(f"{COUNTRIES_PATH}: {type(err).__name__}") from err
        rows = payload.get("data") if isinstance(payload, dict) else payload
        if isinstance(rows, dict):
            rows = rows.get("list")
        if not isinstance(rows, list):
            raise HomerunConnectionError(f"{COUNTRIES_PATH}: unexpected answer")
        countries = [Country.from_api(r) for r in rows if isinstance(r, dict)]
        return [c for c in countries if c is not None]

    # --- Account and devices ------------------------------------------------------------

    async def families(self) -> list[dict[str, Any]]:
        data = await self.request("/app/v1/family/list", {})
        return list((data or {}).get("list") or [])

    async def devices(self, family_id: int) -> list[Device]:
        data = await self.request(
            "/app/v1/devices/list", {"familyId": family_id, "page": 1, "limit": 100}
        )
        return [Device.from_api(d) for d in (data or {}).get("list") or [] if d.get("deviceSerial")]

    async def litter_boxes(self, families: list[dict[str, Any]] | None = None) -> list[Device]:
        """All litter boxes of every family of the account."""
        found: dict[str, Device] = {}
        if families is None:
            families = await self.families()
        for family in families:
            if family.get("id") is None:
                continue
            for dev in await self.devices(family["id"]):
                if dev.categ == CATEG_LITTER_BOX:
                    found.setdefault(dev.serial, dev)
        return list(found.values())

    async def device_status(self, serial: str) -> int:
        data = await self.request("/app/v1/devices/status", {"deviceSerial": serial})
        return int((data or {}).get("status") or 0)

    async def version_info(self, serial: str) -> dict[str, Any]:
        return await self.request("/app/v1/devices/versionInfo", {"deviceSerial": serial}) or {}

    async def toilet_visits(self, serial: str, day: date) -> list[ToiletVisit]:
        data = await self.request(
            "/app/v1/devicesToiletData/list", {"deviceSerial": serial, "doDate": day.isoformat()}
        )
        visits = [ToiletVisit.from_api(r) for r in (data or {}).get("list") or []]
        return sorted((v for v in visits if v), key=lambda v: v.time)

    async def cleanings(self, serial: str, day: date) -> list[datetime]:
        data = await self.request(
            "/app/v1/devicesCleanData/list", {"deviceSerial": serial, "doDate": day.isoformat()}
        )
        times = [parse_dt(r.get("dateTime")) for r in (data or {}).get("list") or []]
        return sorted(t for t in times if t)

    async def faults(self, serial: str) -> list[str]:
        """Active exceptions (`detailsTopKey` are localisation keys of the app)."""
        data = await self.request("/app/v1/devicesExceptionStatus/list", {"deviceSerial": serial})
        out = []
        for item in (data or {}).get("list") or []:
            key = item.get("detailsTopKey") or item.get("detailsTopDes")
            if key:
                out.append(str(key))
        return out

    # --- EZVIZ otap proxy ---------------------------------------------------------------

    async def _otap(
        self,
        serial: str,
        *,
        url: str,
        method: str,
        identifier_key: str,
        identifier: str,
        body: str,
        category: str,
        domain: str,
    ) -> Any:
        headers = {
            "Content-Type": "application/json",
            "deviceSerial": serial,
            "localIndex": 0,
            "resourceCategory": category,
            "domainIdentifier": domain,
            identifier_key: identifier,
        }
        data = {
            "url": url,
            "method": method,
            "headers": json.dumps(headers, separators=(",", ":")),
            "body": body,
        }
        result = await self.request("/app/v1/devices/control", data)
        if result is None:
            result = {}
        if not isinstance(result, dict):
            raise HomerunApiError("?", "unexpected otap answer", f"otap {identifier}")
        meta = result.get("meta") or {}
        meta_code = str(meta.get("code", CODE_OK))
        if meta_code != CODE_OK:
            raise HomerunApiError(meta_code, str(meta.get("message") or ""), f"otap {identifier}")
        return result.get("data")

    async def get_prop(
        self, serial: str, name: str, *, category: str = CATEGORY_GLOBAL, domain: str = DOMAIN_CUSTOM
    ) -> Any:
        return await self._otap(
            serial, url=OTAP_PROP, method="GET", identifier_key="propIdentifier",
            identifier=name, body="{}", category=category, domain=domain,
        )

    async def set_prop(
        self,
        serial: str,
        name: str,
        value: Any,
        *,
        category: str = CATEGORY_GLOBAL,
        domain: str = DOMAIN_CUSTOM,
    ) -> Any:
        return await self._otap(
            serial, url=OTAP_PROP, method="PUT", identifier_key="propIdentifier",
            identifier=name, body=json.dumps(value, separators=(",", ":")),
            category=category, domain=domain,
        )

    async def action(
        self,
        serial: str,
        name: str,
        body: str,
        *,
        category: str = CATEGORY_GLOBAL,
        domain: str = DOMAIN_CUSTOM,
    ) -> Any:
        """Invoke an action. `body` goes on the wire as is, the way the app builds it:
        a JSON object string for some actions, a bare value like `1` for others.
        """
        return await self._otap(
            serial, url=OTAP_ACTION, method="PUT", identifier_key="actionIdentifier",
            identifier=name, body=body, category=category, domain=domain,
        )

    # --- Litter box commands ------------------------------------------------------------

    async def clean_now(self, serial: str) -> None:
        # DeviceCatLitterBoxFragment.SetManualShovel: JSONObject({"value": null})
        await self.action(serial, "ManualShovel", '{"value":null}')

    async def level_litter(self, serial: str) -> None:
        """Not on the CS106 (code 4000); the app hides it for EZVIZ boxes."""
        await self.action(serial, "ManualLayingCatLitter", "1")

    async def refill_litter(self, serial: str, portions: int = 1) -> None:
        if not 1 <= portions <= 3:
            raise ValueError("portions must be 1..3")
        await self.action(serial, "AutomaticSand", str(portions))

    # --- Composite settings: read-modify-write ------------------------------------------

    async def update_auto_clean(
        self, serial: str, *, enabled: bool | None = None, delay_min: int | None = None
    ) -> AutoClean:
        """Change one field of AutoShovel, keeping the other as the box has it now."""
        if delay_min is not None and not CLEAN_DELAY_RANGE[0] <= delay_min <= CLEAN_DELAY_RANGE[1]:
            raise ValueError(f"delay must be {CLEAN_DELAY_RANGE[0]}..{CLEAN_DELAY_RANGE[1]} min")
        current = AutoClean.from_api(await self.get_prop(serial, "AutoShovel"))
        if current is None:
            raise HomerunApiError("?", "cannot read current AutoShovel", "otap AutoShovel")
        new = AutoClean(
            enabled=current.enabled if enabled is None else enabled,
            delay_min=current.delay_min if delay_min is None else delay_min,
        )
        await self.set_prop(serial, "AutoShovel", new.to_api())
        return new

    async def update_night_mode(self, serial: str, *, enabled: bool) -> NightMode:
        """Switch night mode, keeping the window as the box has it now."""
        current = NightMode.from_api(await self.get_prop(serial, "NightMode"))
        if current is None:
            raise HomerunApiError("?", "cannot read current NightMode", "otap NightMode")
        new = NightMode(enabled=enabled, start_s=current.start_s, end_s=current.end_s)
        await self.set_prop(serial, "NightMode", new.to_api())
        return new

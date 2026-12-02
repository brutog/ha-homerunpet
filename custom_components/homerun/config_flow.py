"""Config flow: log in with the homerunPET account, or paste the token the app uses.

Logging in keeps working on its own: when the cloud rejects the token, the integration
logs in again. The cloud keeps one session per account, so this logs the phone app out.
Pasting the app's token shares the app's session instead, but the token has to be
pasted again whenever the cloud drops it.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import SOURCE_REAUTH, ConfigFlow, ConfigFlowResult
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from . import client_lang
from .api import Country, HomerunAuthError, HomerunClient, HomerunError, LoginAccount
from .api.client import _client_device_id
from .api.const import BASE_URLS, build_for_region
from .api.signing import hash_password
from .const import (
    CONF_ACCOUNT,
    CONF_ACCOUNT_KIND,
    CONF_BASE_URL,
    CONF_CLIENT_DEVICE_ID,
    CONF_COUNTRY,
    CONF_LOGIN,
    CONF_PASSWORD,
    CONF_REGION,
    CONF_TOKEN,
    DEFAULT_REGION,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

REGION_SELECTOR = selector.SelectSelector(
    selector.SelectSelectorConfig(
        options=list(BASE_URLS), translation_key="region", mode=selector.SelectSelectorMode.DROPDOWN
    )
)
KIND_SELECTOR = selector.SelectSelector(
    selector.SelectSelectorConfig(
        options=["email", "phone"],
        translation_key="account_kind",
        mode=selector.SelectSelectorMode.LIST,
    )
)
PASSWORD_SELECTOR = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)

# ISO codes Home Assistant uses where the app's list has its own code.
COUNTRY_ALIASES = {"US": "USA"}


class HomerunConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._region = DEFAULT_REGION
        self._base_url: str | None = None
        self._device_id = _client_device_id()
        self._countries: list[Country] = []
        self._login: LoginAccount | None = None

    def _client(self, token: str | None = None) -> HomerunClient:
        return HomerunClient(
            async_get_clientsession(self.hass),
            token,
            base_url=self._base_url or BASE_URLS[self._region],
            build=build_for_region(self._region),
            lang=client_lang(self.hass),
            time_zone=str(self.hass.config.time_zone),
            client_device_id=self._device_id,
        )

    async def _validate(self, token: str) -> tuple[str | None, str | None]:
        """Return (unique_id, error)."""
        client = self._client(token)
        try:
            families = await client.families()
            boxes = await client.litter_boxes(families)
        except HomerunAuthError:
            return None, "invalid_auth"
        except HomerunError as err:
            _LOGGER.debug("homerun validation failed: %s", err)
            return None, "cannot_connect"
        if not boxes:
            return None, "no_devices"
        ids = [f["id"] for f in families if f.get("id") is not None]
        if not ids:
            return None, "no_devices"
        return f"family_{min(ids)}", None

    async def _finish(self, unique_id: str, token: str) -> ConfigFlowResult:
        await self.async_set_unique_id(unique_id)
        data: dict[str, Any] = {
            CONF_TOKEN: token,
            CONF_REGION: self._region,
            CONF_CLIENT_DEVICE_ID: self._device_id,
        }
        if self._base_url:
            data[CONF_BASE_URL] = self._base_url
        # A token entry drops a stored login; a login entry stores it.
        data[CONF_LOGIN] = self._login.to_dict() if self._login else None
        if self.source == SOURCE_REAUTH:
            self._abort_if_unique_id_mismatch(reason="wrong_account")
            return self.async_update_reload_and_abort(self._get_reauth_entry(), data=data)
        self._abort_if_unique_id_configured(updates=data)
        return self.async_create_entry(title="homerunPET", data=data)

    async def _login_and_finish(self, login: LoginAccount) -> tuple[ConfigFlowResult | None, str]:
        """Log in, check the account has a litter box, save. Returns (result, error)."""
        try:
            token = await self._client().login(login)
        except HomerunAuthError as err:
            _LOGGER.debug("homerun login rejected: %s", err)
            return None, "invalid_auth"
        except HomerunError as err:
            _LOGGER.debug("homerun login failed: %s", err)
            return None, "cannot_connect"
        unique_id, error = await self._validate(token)
        if error is not None:
            return None, error
        self._login = login
        return await self._finish(unique_id, token), ""

    # --- Steps ------------------------------------------------------------------------

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(step_id="user", menu_options=["account", "token"])

    async def async_step_account(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Log in with email or phone and password."""
        if not self._countries:
            try:
                self._countries = await self._client().countries()
            except HomerunError as err:
                _LOGGER.debug("homerun country list failed: %s", err)
                return self.async_abort(reason="cannot_connect")
        by_code = {c.code: c for c in self._countries}

        errors: dict[str, str] = {}
        if user_input is not None:
            country = by_code.get(user_input[CONF_COUNTRY])
            if country is None:
                errors[CONF_COUNTRY] = "unknown_country"
            else:
                self._region = country.run_env if country.run_env in BASE_URLS else "us"
                self._base_url = country.api_url
                login = LoginAccount(
                    kind=user_input[CONF_ACCOUNT_KIND],
                    account=user_input[CONF_ACCOUNT].strip(),
                    password_hash=hash_password(user_input[CONF_PASSWORD]),
                    country_code=country.code,
                    region=country.region,
                    area_code=country.area_code,
                )
                result, error = await self._login_and_finish(login)
                if result is not None:
                    return result
                errors["base"] = error

        home = str(self.hass.config.country or "")
        default_country = COUNTRY_ALIASES.get(home, home)
        if default_country not in by_code:
            default_country = None
        options = [
            selector.SelectOptionDict(value=c.code, label=c.name)
            for c in sorted(self._countries, key=lambda c: c.name.casefold())
        ]
        country_key = (
            vol.Required(CONF_COUNTRY, default=default_country)
            if default_country
            else vol.Required(CONF_COUNTRY)
        )
        schema = vol.Schema(
            {
                country_key: selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=options, mode=selector.SelectSelectorMode.DROPDOWN
                    )
                ),
                vol.Required(CONF_ACCOUNT_KIND, default="email"): KIND_SELECTOR,
                vol.Required(CONF_ACCOUNT): str,
                vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR,
            }
        )
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(
                schema, {k: v for k, v in user_input.items() if k != CONF_PASSWORD}
            )
        return self.async_show_form(step_id="account", data_schema=schema, errors=errors)

    async def async_step_token(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Paste the token the app already uses."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._region = user_input[CONF_REGION]
            self._base_url = None
            self._login = None
            token = user_input[CONF_TOKEN].strip()
            unique_id, error = await self._validate(token)
            if error is None:
                return await self._finish(unique_id, token)
            errors["base"] = error

        schema = vol.Schema(
            {
                vol.Required(CONF_TOKEN): PASSWORD_SELECTOR,
                vol.Required(CONF_REGION, default=self._region): REGION_SELECTOR,
            }
        )
        return self.async_show_form(step_id="token", data_schema=schema, errors=errors)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        self._region = entry_data.get(CONF_REGION, DEFAULT_REGION)
        self._base_url = entry_data.get(CONF_BASE_URL)
        self._device_id = entry_data.get(CONF_CLIENT_DEVICE_ID) or self._device_id
        self._login = LoginAccount.from_dict(entry_data.get(CONF_LOGIN))
        if self._login is not None:
            return await self.async_step_reauth_password()
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_password(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """The stored login was rejected (password changed?): ask for the password."""
        assert self._login is not None
        errors: dict[str, str] = {}
        if user_input is not None:
            login = LoginAccount(
                kind=self._login.kind,
                account=self._login.account,
                password_hash=hash_password(user_input[CONF_PASSWORD]),
                country_code=self._login.country_code,
                region=self._login.region,
                area_code=self._login.area_code,
            )
            result, error = await self._login_and_finish(login)
            if result is not None:
                return result
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_password",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD_SELECTOR}),
            description_placeholders={"account": self._login.account},
            errors=errors,
        )

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            token = user_input[CONF_TOKEN].strip()
            unique_id, error = await self._validate(token)
            if error is None:
                return await self._finish(unique_id, token)
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_TOKEN): PASSWORD_SELECTOR}),
            errors=errors,
        )

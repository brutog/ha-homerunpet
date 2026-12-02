"""homerunPET (霍曼宠物) litter boxes via the homerun cloud."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import HomerunAuthError, HomerunClient, HomerunError, LoginAccount
from .api.const import BASE_URLS, build_for_region
from .const import (
    CONF_BASE_URL,
    CONF_CLIENT_DEVICE_ID,
    CONF_LOGIN,
    CONF_REGION,
    CONF_TOKEN,
    DEFAULT_REGION,
    DOMAIN,
)
from .coordinator import HomerunConfigEntry, HomerunCoordinator

# (platform, key) of entities from earlier versions that the box does not support.
REMOVED = (("button", "level_litter"),)

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.EVENT,
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.SWITCH,
]


def client_lang(hass: HomeAssistant) -> str:
    return "RU" if str(hass.config.language or "").lower().startswith("ru") else "EN"


def make_client(
    hass: HomeAssistant,
    data: dict[str, Any],
    on_token: Callable[[str], None] | None = None,
) -> HomerunClient:
    region = data.get(CONF_REGION, DEFAULT_REGION)
    return HomerunClient(
        async_get_clientsession(hass),
        data.get(CONF_TOKEN),
        base_url=data.get(CONF_BASE_URL) or BASE_URLS[region],
        build=build_for_region(region),
        lang=client_lang(hass),
        time_zone=str(hass.config.time_zone),
        client_device_id=data.get(CONF_CLIENT_DEVICE_ID),
        account=LoginAccount.from_dict(data.get(CONF_LOGIN)),
        on_token=on_token,
    )


async def async_setup_entry(hass: HomeAssistant, entry: HomerunConfigEntry) -> bool:
    def save_token(token: str) -> None:
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_TOKEN: token})

    client = make_client(hass, dict(entry.data), on_token=save_token)
    try:
        devices = await client.litter_boxes()
    except HomerunAuthError as err:
        raise ConfigEntryAuthFailed("The homerun login is no longer valid") from err
    except HomerunError as err:
        raise ConfigEntryNotReady(str(err)) from err

    registry = er.async_get(hass)
    for dev in devices:
        for platform, key in REMOVED:
            if entity_id := registry.async_get_entity_id(platform, DOMAIN, f"{dev.serial}_{key}"):
                registry.async_remove(entity_id)

    coordinator = HomerunCoordinator(hass, entry, client, devices)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HomerunConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

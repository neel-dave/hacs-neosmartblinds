"""NeoSmartBlinds — local hub (TCP/HTTP) + cloud OAuth 2.1 integration."""
from __future__ import annotations

import logging
import time

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant, ServiceCall
import homeassistant.helpers.config_validation as cv

from .cloud_api import NeoCloudAPI, NeoCloudAuth
from .const import (
    ATTR_BLIND_CODE,
    ATTR_COMMAND,
    ATTR_SCENE_ID,
    CONF_ACCESS_TOKEN,
    CONF_CONTROL_MODE,
    CONF_HUB_ID,
    CONF_PROTOCOL,
    CONF_REFRESH_TOKEN,
    CONF_RETRIES,
    CONF_TOKEN_EXPIRY,
    CONTROL_MODE_CLOUD,
    CONTROL_MODE_LOCAL,
    DEFAULT_RETRIES,
    DOMAIN,
    PLATFORMS,
    SERVICE_ACTIVATE_SCENE,
    SERVICE_SEND_COMMAND,
)
from .neo_hub import NeoHub

_LOGGER = logging.getLogger(__name__)

# Key in hass.data[DOMAIN][entry_id] for the active hub/api object
DATA_HUB = "hub"
DATA_CLOUD_API = "cloud_api"
DATA_CLOUD_AUTH = "cloud_auth"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up NeoSmartBlinds from a config entry."""
    data = entry.data
    options = entry.options
    mode = data.get(CONF_CONTROL_MODE, CONTROL_MODE_LOCAL)
    retries = options.get(CONF_RETRIES, data.get(CONF_RETRIES, DEFAULT_RETRIES))

    entry_data: dict = {"mode": mode}

    if mode == CONTROL_MODE_LOCAL:
        hub = NeoHub(
            host=data[CONF_HOST],
            hub_id=data[CONF_HUB_ID],
            protocol=options.get(CONF_PROTOCOL, data.get(CONF_PROTOCOL, "tcp")),
            port=data.get(CONF_PORT),
            retries=retries,
        )
        entry_data[DATA_HUB] = hub

    elif mode == CONTROL_MODE_CLOUD:
        async def _token_updated(access_token: str, refresh_token: str, expires_at: float):
            """Persist refreshed tokens back to config entry."""
            new_data = {
                **entry.data,
                CONF_ACCESS_TOKEN: access_token,
                CONF_REFRESH_TOKEN: refresh_token,
                CONF_TOKEN_EXPIRY: expires_at,
            }
            hass.config_entries.async_update_entry(entry, data=new_data)

        auth = NeoCloudAuth(
            access_token=data[CONF_ACCESS_TOKEN],
            refresh_token=data[CONF_REFRESH_TOKEN],
            expires_at=data.get(CONF_TOKEN_EXPIRY, time.time() + 3600),
            update_callback=_token_updated,
        )
        cloud_api = NeoCloudAPI(auth, retries=retries)
        entry_data[DATA_CLOUD_AUTH] = auth
        entry_data[DATA_CLOUD_API] = cloud_api

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = entry_data

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    # ─── Register services ────────────────────────────────────────────────────

    async def handle_activate_scene(call: ServiceCall) -> None:
        scene_id = call.data[ATTR_SCENE_ID]
        ed = hass.data[DOMAIN].get(entry.entry_id, {})
        if ed.get("mode") == CONTROL_MODE_LOCAL:
            hub: NeoHub = ed[DATA_HUB]
            success = await hub.async_send_scene(scene_id)
        else:
            cloud: NeoCloudAPI = ed[DATA_CLOUD_API]
            ctrl_id = entry.data.get("controller_id", "")
            success = await cloud.async_activate_scene(ctrl_id, scene_id)
        if not success:
            _LOGGER.error("NeoSmartBlinds: failed to activate scene '%s'", scene_id)

    async def handle_send_command(call: ServiceCall) -> None:
        blind_code = call.data[ATTR_BLIND_CODE]
        command = call.data[ATTR_COMMAND]
        ed = hass.data[DOMAIN].get(entry.entry_id, {})
        if ed.get("mode") == CONTROL_MODE_LOCAL:
            hub: NeoHub = ed[DATA_HUB]
            success = await hub.async_send_command(blind_code, command)
        else:
            _LOGGER.warning(
                "send_command service is only supported in local mode. "
                "In cloud mode, use cover services instead."
            )
            success = False
        if not success:
            _LOGGER.error(
                "NeoSmartBlinds: failed to send command '%s' to '%s'", command, blind_code
            )

    hass.services.async_register(
        DOMAIN,
        SERVICE_ACTIVATE_SCENE,
        handle_activate_scene,
        schema=vol.Schema({vol.Required(ATTR_SCENE_ID): cv.string}),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_COMMAND,
        handle_send_command,
        schema=vol.Schema(
            {
                vol.Required(ATTR_BLIND_CODE): cv.string,
                vol.Required(ATTR_COMMAND): cv.string,
            }
        ),
    )

    entry.async_on_unload(entry.add_update_listener(_async_update_options))
    return True


async def _async_update_options(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unloaded

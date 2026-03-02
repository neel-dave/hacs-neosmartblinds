"""NeoSmartBlinds Cover — local hub and cloud control."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.components.cover import (
    ATTR_POSITION,
    ATTR_TILT_POSITION,
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .cloud_api import NeoCloudAPI
from .const import (
    CONF_BLIND_CODE,
    CONF_BLINDS,
    CONF_CLOSE_TIME,
    CONF_CONTROL_MODE,
    CONF_HUB_ID,
    CONF_MOTOR_CODE,
    CONF_PERCENT_SUPPORT,
    CONF_RAIL,
    CONF_START_POSITION,
    CONTROL_MODE_CLOUD,
    CONTROL_MODE_LOCAL,
    DEFAULT_CLOSE_TIME,
    DEFAULT_PERCENT_SUPPORT,
    DEFAULT_RAIL,
    DEFAULT_START_POSITION,
    DOMAIN,
)
from .neo_hub import (
    CMD_DOWN,
    CMD_FAV1,
    CMD_FAV2,
    CMD_MICRO_DOWN,
    CMD_MICRO_UP,
    CMD_POS,
    CMD_STOP,
    CMD_UP,
    NeoHub,
)

_LOGGER = logging.getLogger(__name__)

SUPPORT_FLAGS = (
    CoverEntityFeature.OPEN
    | CoverEntityFeature.CLOSE
    | CoverEntityFeature.STOP
    | CoverEntityFeature.SET_POSITION
    | CoverEntityFeature.OPEN_TILT
    | CoverEntityFeature.CLOSE_TILT
    | CoverEntityFeature.SET_TILT_POSITION
)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up cover entities from config entry."""
    entry_data = hass.data[DOMAIN][config_entry.entry_id]
    mode = entry_data["mode"]
    hub_id = config_entry.data.get(CONF_HUB_ID, config_entry.data.get("account_id", ""))

    entities: list[CoverEntity] = []

    if mode == CONTROL_MODE_LOCAL:
        hub: NeoHub = entry_data["hub"]
        for blind_cfg in config_entry.data.get(CONF_BLINDS, []):
            entities.append(
                NeoLocalBlindCover(
                    hub=hub,
                    hub_id=hub_id,
                    name=blind_cfg[CONF_NAME],
                    blind_code=blind_cfg[CONF_BLIND_CODE],
                    close_time=blind_cfg.get(CONF_CLOSE_TIME, DEFAULT_CLOSE_TIME),
                    motor_code=blind_cfg.get(CONF_MOTOR_CODE, ""),
                    rail=blind_cfg.get(CONF_RAIL, DEFAULT_RAIL),
                    percent_support=blind_cfg.get(CONF_PERCENT_SUPPORT, DEFAULT_PERCENT_SUPPORT),
                    start_position=blind_cfg.get(CONF_START_POSITION, DEFAULT_START_POSITION),
                    entry_id=config_entry.entry_id,
                )
            )

    elif mode == CONTROL_MODE_CLOUD:
        cloud_api: NeoCloudAPI = entry_data["cloud_api"]
        controller_id = config_entry.data.get("controller_id", "")
        for blind in config_entry.data.get("discovered_blinds", []):
            entities.append(
                NeoCloudBlindCover(
                    cloud_api=cloud_api,
                    controller_id=controller_id,
                    blind_data=blind,
                    account_id=hub_id,
                    entry_id=config_entry.entry_id,
                )
            )

    async_add_entities(entities)


# ─── Local cover ─────────────────────────────────────────────────────────────

class NeoLocalBlindCover(CoverEntity):
    """Cover entity using direct local hub communication."""

    _attr_device_class = CoverDeviceClass.BLIND
    _attr_supported_features = SUPPORT_FLAGS

    def __init__(
        self,
        hub: NeoHub,
        hub_id: str,
        name: str,
        blind_code: str,
        close_time: int,
        motor_code: str,
        rail: int,
        percent_support: int,
        start_position: int,
        entry_id: str,
    ) -> None:
        self._hub = hub
        self._blind_code = blind_code
        self._motor_code = motor_code
        self._close_time = close_time
        self._rail = rail
        self._percent_support = percent_support

        self._attr_name = name
        self._attr_unique_id = f"{hub_id}_{blind_code}_{rail}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{hub_id}_{blind_code}")},
            name=name,
            manufacturer="NeoSmartBlinds",
            model="Smart Blind (Local)",
        )
        self._position = start_position
        self._is_closed = start_position == 0
        self._tilt_position = 50
        self._moving_task: asyncio.Task | None = None

    @property
    def current_cover_position(self) -> int:
        return self._position

    @property
    def current_cover_tilt_position(self) -> int:
        return self._tilt_position

    @property
    def is_closed(self) -> bool:
        return self._is_closed

    async def async_open_cover(self, **kwargs: Any) -> None:
        if await self._send(CMD_UP):
            self._position = 100
            self._is_closed = False
            self.async_write_ha_state()

    async def async_close_cover(self, **kwargs: Any) -> None:
        if await self._send(CMD_DOWN):
            self._position = 0
            self._is_closed = True
            self.async_write_ha_state()

    async def async_stop_cover(self, **kwargs: Any) -> None:
        if self._moving_task and not self._moving_task.done():
            self._moving_task.cancel()
        await self._send(CMD_STOP)

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        position = kwargs.get(ATTR_POSITION, 50)

        if self._percent_support == 0:
            if position == 50:
                await self._send_fav(1)
            elif position == 51:
                await self._send_fav(2)
            return

        if self._percent_support == 1:
            pos_str = f"{position:03d}"
            if await self._send(f"{CMD_POS}{pos_str}"):
                self._position = position
                self._is_closed = position == 0
                self.async_write_ha_state()
            return

        if self._percent_support == 2:
            if not self._close_time:
                _LOGGER.warning(
                    "NeoSmartBlinds '%s': close_time not set — use the Calibrate button "
                    "to measure it before using the position slider.",
                    self._attr_name,
                )
                return
            await self._emulate_position(position)

    async def _emulate_position(self, target: int) -> None:
        diff = target - self._position
        if diff == 0:
            return
        move_time = abs(diff) / 100.0 * self._close_time
        cmd = CMD_UP if diff > 0 else CMD_DOWN
        await self._send(cmd)
        self._moving_task = self.hass.async_create_task(
            self._stop_after(move_time, target)
        )

    async def _stop_after(self, delay: float, target: int) -> None:
        try:
            await asyncio.sleep(delay)
            await self._send(CMD_STOP)
            self._position = target
            self._is_closed = target == 0
            self.async_write_ha_state()
        except asyncio.CancelledError:
            pass

    async def async_open_cover_tilt(self, **kwargs: Any) -> None:
        await self._send("u2" if self._rail == 2 else CMD_MICRO_UP)

    async def async_close_cover_tilt(self, **kwargs: Any) -> None:
        await self._send("d2" if self._rail == 2 else CMD_MICRO_DOWN)

    async def async_set_cover_tilt_position(self, **kwargs: Any) -> None:
        tilt = kwargs.get(ATTR_TILT_POSITION, 50)
        if tilt < 50:
            await self._send_fav(1)
            self._tilt_position = 25
        elif tilt > 50:
            await self._send_fav(2)
            self._tilt_position = 75
        else:
            await self._send(CMD_STOP)
        self.async_write_ha_state()

    async def _send_fav(self, slot: int) -> bool:
        cmd = CMD_FAV1 if slot == 1 else CMD_FAV2
        ok = await self._send(cmd)
        if ok:
            self._position = 50
            self._is_closed = False
            self.async_write_ha_state()
        return ok

    async def _send(self, command: str) -> bool:
        return await self._hub.async_send_command(
            self._blind_code, command, self._motor_code
        )

    def set_close_time(self, seconds: float) -> None:
        """Called by calibration button to store the measured close time."""
        self._close_time = seconds
        _LOGGER.info(
            "NeoSmartBlinds '%s': close_time calibrated to %.1fs", self._attr_name, seconds
        )


# ─── Cloud cover ─────────────────────────────────────────────────────────────

class NeoCloudBlindCover(CoverEntity):
    """Cover entity using the NeoSmartBlinds cloud API (OAuth 2.1)."""

    _attr_device_class = CoverDeviceClass.BLIND
    _attr_supported_features = (
        CoverEntityFeature.OPEN
        | CoverEntityFeature.CLOSE
        | CoverEntityFeature.STOP
        | CoverEntityFeature.SET_POSITION
    )

    def __init__(
        self,
        cloud_api: NeoCloudAPI,
        controller_id: str,
        blind_data: dict,
        account_id: str,
        entry_id: str,
    ) -> None:
        self._api = cloud_api
        self._controller_id = controller_id
        self._blind_id = blind_data.get("id", "")
        self._motor_type = blind_data.get("motor_type", "")

        name = blind_data.get("name", f"Blind {self._blind_id}")
        self._attr_name = name
        self._attr_unique_id = f"cloud_{account_id}_{self._blind_id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"cloud_{account_id}_{self._blind_id}")},
            name=name,
            manufacturer="NeoSmartBlinds",
            model=f"Smart Blind (Cloud) — {self._motor_type}",
        )
        self._position: int = blind_data.get("position", 50)
        self._is_closed: bool = self._position == 0

    @property
    def current_cover_position(self) -> int:
        return self._position

    @property
    def is_closed(self) -> bool:
        return self._is_closed

    async def async_open_cover(self, **kwargs: Any) -> None:
        if await self._api.async_send_blind_command(
            self._controller_id, self._blind_id, "up"
        ):
            self._position = 100
            self._is_closed = False
            self.async_write_ha_state()

    async def async_close_cover(self, **kwargs: Any) -> None:
        if await self._api.async_send_blind_command(
            self._controller_id, self._blind_id, "dn"
        ):
            self._position = 0
            self._is_closed = True
            self.async_write_ha_state()

    async def async_stop_cover(self, **kwargs: Any) -> None:
        await self._api.async_send_blind_command(
            self._controller_id, self._blind_id, "sp"
        )

    async def async_set_cover_position(self, **kwargs: Any) -> None:
        position = kwargs.get(ATTR_POSITION, 50)
        cmd = f"pd{position:03d}"
        if await self._api.async_send_blind_command(
            self._controller_id, self._blind_id, cmd
        ):
            self._position = position
            self._is_closed = position == 0
            self.async_write_ha_state()

    async def async_update(self) -> None:
        """Poll cloud for current blind state."""
        try:
            blinds = await self._api.async_get_blinds(self._controller_id)
            for b in blinds:
                if b.get("id") == self._blind_id:
                    self._position = b.get("position", self._position)
                    self._is_closed = self._position == 0
                    break
        except Exception:  # pylint: disable=broad-except
            pass

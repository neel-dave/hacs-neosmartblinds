"""NeoSmartBlinds Buttons — scenes, favourites, and calibration."""
from __future__ import annotations

import asyncio
import logging
import time

from homeassistant.components.button import ButtonEntity
from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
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
    CONF_SCENE_ID,
    CONF_SCENE_NAME,
    CONF_SCENES,
    CONTROL_MODE_CLOUD,
    CONTROL_MODE_LOCAL,
    DOMAIN,
)
from .neo_hub import CMD_FAV1, CMD_FAV2, CMD_UP, NeoHub

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up button entities."""
    entry_data = hass.data[DOMAIN][config_entry.entry_id]
    mode = entry_data["mode"]
    hub_id = config_entry.data.get(CONF_HUB_ID, config_entry.data.get("account_id", ""))

    entities: list = []

    if mode == CONTROL_MODE_LOCAL:
        hub: NeoHub = entry_data["hub"]

        # Scene buttons (manually configured)
        for scene in config_entry.data.get(CONF_SCENES, []):
            entities.append(
                NeoLocalSceneButton(
                    hub=hub,
                    hub_id=hub_id,
                    scene_id=scene[CONF_SCENE_ID],
                    scene_name=scene[CONF_SCENE_NAME],
                )
            )

        # Fav1 / Fav2 buttons + calibration buttons per blind
        for blind_cfg in config_entry.data.get(CONF_BLINDS, []):
            blind_code = blind_cfg[CONF_BLIND_CODE]
            blind_name = blind_cfg.get("name", blind_code)
            motor_code = blind_cfg.get(CONF_MOTOR_CODE, "")
            unique_base = f"{hub_id}_{blind_code}"

            # Favourite position buttons
            for slot in (1, 2):
                entities.append(
                    NeoLocalFavButton(
                        hub=hub,
                        hub_id=hub_id,
                        blind_code=blind_code,
                        blind_name=blind_name,
                        motor_code=motor_code,
                        slot=slot,
                    )
                )

            # Calibration button pair — shared mutable state between start & mark
            cal_state: dict = {"started_at": None, "calibrating": False}
            device_info = DeviceInfo(
                identifiers={(DOMAIN, unique_base)},
                name=blind_name,
                manufacturer="NeoSmartBlinds",
                model="Smart Blind (Local)",
            )

            entities.append(
                NeoCalibrationStartButton(
                    hub=hub,
                    blind_code=blind_code,
                    motor_code=motor_code,
                    blind_name=blind_name,
                    unique_base=unique_base,
                    cal_state=cal_state,
                    device_info=device_info,
                )
            )
            entities.append(
                NeoCalibrationMarkClosedButton(
                    blind_code=blind_code,
                    blind_name=blind_name,
                    unique_base=unique_base,
                    cal_state=cal_state,
                    device_info=device_info,
                    config_entry=config_entry,
                )
            )

    elif mode == CONTROL_MODE_CLOUD:
        cloud_api: NeoCloudAPI = entry_data["cloud_api"]
        controller_id = config_entry.data.get("controller_id", "")
        account_id = config_entry.data.get("account_id", hub_id)

        # Cloud scene buttons (auto-discovered)
        for scene in config_entry.data.get("discovered_scenes", []):
            entities.append(
                NeoCloudSceneButton(
                    cloud_api=cloud_api,
                    controller_id=controller_id,
                    scene_id=scene.get("id", ""),
                    scene_name=scene.get("name", scene.get("id", "Scene")),
                    account_id=account_id,
                )
            )

        # Fav buttons for cloud blinds that support it
        for blind in config_entry.data.get("discovered_blinds", []):
            motor_type = blind.get("motor_type", "")
            if motor_type in ("no", "rx"):
                blind_id = blind.get("id", "")
                blind_name = blind.get("name", blind_id)
                for slot in (1, 2):
                    entities.append(
                        NeoCloudFavButton(
                            cloud_api=cloud_api,
                            controller_id=controller_id,
                            blind_id=blind_id,
                            blind_name=blind_name,
                            slot=slot,
                            account_id=account_id,
                        )
                    )

    async_add_entities(entities)


# ─── Local scene button ───────────────────────────────────────────────────────

class NeoLocalSceneButton(ButtonEntity):
    def __init__(self, hub: NeoHub, hub_id: str, scene_id: str, scene_name: str) -> None:
        self._hub = hub
        self._scene_id = scene_id
        self._attr_name = f"Scene: {scene_name}"
        self._attr_unique_id = f"{hub_id}_scene_{scene_id}"
        self._attr_icon = "mdi:blinds"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, hub_id)},
            name=f"NeoSmartBlinds Hub",
            manufacturer="NeoSmartBlinds",
            model="Smart Hub",
        )

    async def async_press(self) -> None:
        ok = await self._hub.async_send_scene(self._scene_id)
        if not ok:
            _LOGGER.error("NeoSmartBlinds: failed to activate scene '%s'", self._scene_id)


# ─── Local fav button ─────────────────────────────────────────────────────────

class NeoLocalFavButton(ButtonEntity):
    def __init__(
        self,
        hub: NeoHub,
        hub_id: str,
        blind_code: str,
        blind_name: str,
        motor_code: str,
        slot: int,
    ) -> None:
        self._hub = hub
        self._blind_code = blind_code
        self._motor_code = motor_code
        self._cmd = CMD_FAV1 if slot == 1 else CMD_FAV2
        self._attr_name = f"{blind_name} Favourite {slot}"
        self._attr_unique_id = f"{hub_id}_{blind_code}_fav{slot}"
        self._attr_icon = "mdi:star" if slot == 1 else "mdi:star-outline"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{hub_id}_{blind_code}")},
            name=blind_name,
            manufacturer="NeoSmartBlinds",
            model="Smart Blind (Local)",
        )

    async def async_press(self) -> None:
        ok = await self._hub.async_send_command(self._blind_code, self._cmd, self._motor_code)
        if not ok:
            _LOGGER.error("NeoSmartBlinds: failed to send fav to '%s'", self._blind_code)


# ─── Cloud scene button ───────────────────────────────────────────────────────

class NeoCloudSceneButton(ButtonEntity):
    def __init__(
        self,
        cloud_api: NeoCloudAPI,
        controller_id: str,
        scene_id: str,
        scene_name: str,
        account_id: str,
    ) -> None:
        self._api = cloud_api
        self._controller_id = controller_id
        self._scene_id = scene_id
        self._attr_name = f"Scene: {scene_name}"
        self._attr_unique_id = f"cloud_{account_id}_scene_{scene_id}"
        self._attr_icon = "mdi:blinds"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"cloud_{account_id}_controller")},
            name="NeoSmartBlinds Controller",
            manufacturer="NeoSmartBlinds",
            model="Smart Hub (Cloud)",
        )

    async def async_press(self) -> None:
        ok = await self._api.async_activate_scene(self._controller_id, self._scene_id)
        if not ok:
            _LOGGER.error("NeoSmartBlinds cloud: failed to activate scene '%s'", self._scene_id)


# ─── Cloud fav button ─────────────────────────────────────────────────────────

class NeoCloudFavButton(ButtonEntity):
    def __init__(
        self,
        cloud_api: NeoCloudAPI,
        controller_id: str,
        blind_id: str,
        blind_name: str,
        slot: int,
        account_id: str,
    ) -> None:
        self._api = cloud_api
        self._controller_id = controller_id
        self._blind_id = blind_id
        self._cmd = "gp" if slot == 1 else "g2"
        self._attr_name = f"{blind_name} Favourite {slot}"
        self._attr_unique_id = f"cloud_{account_id}_{blind_id}_fav{slot}"
        self._attr_icon = "mdi:star" if slot == 1 else "mdi:star-outline"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"cloud_{account_id}_{blind_id}")},
            name=blind_name,
            manufacturer="NeoSmartBlinds",
            model="Smart Blind (Cloud)",
        )

    async def async_press(self) -> None:
        ok = await self._api.async_send_blind_command(
            self._controller_id, self._blind_id, self._cmd
        )
        if not ok:
            _LOGGER.error(
                "NeoSmartBlinds cloud: failed to send fav to blind '%s'", self._blind_id
            )


# ─── Calibration: Start ───────────────────────────────────────────────────────

class NeoCalibrationStartButton(ButtonEntity):
    """Opens the blind fully and starts the calibration timer.

    How to calibrate:
      1. Press this button — the blind opens fully
      2. Close the blind using the cover entity's Close button
      3. The moment the blind stops moving, press 'Mark as Closed'
      4. close_time is saved and the position slider will work immediately
    """

    _attr_icon = "mdi:timer-play-outline"

    def __init__(
        self,
        hub: NeoHub,
        blind_code: str,
        motor_code: str,
        blind_name: str,
        unique_base: str,
        cal_state: dict,
        device_info: DeviceInfo,
    ) -> None:
        self._hub = hub
        self._blind_code = blind_code
        self._motor_code = motor_code
        self._cal_state = cal_state
        self._attr_name = f"{blind_name} Start Calibration"
        self._attr_unique_id = f"{unique_base}_cal_start"
        self._attr_device_info = device_info

    async def async_press(self) -> None:
        """Open the blind and start timing."""
        _LOGGER.info(
            "NeoSmartBlinds calibration: opening '%s' — close it and press "
            "'Mark as Closed' when the blind stops.",
            self._blind_code,
        )
        ok = await self._hub.async_send_command(self._blind_code, CMD_UP, self._motor_code)
        if not ok:
            _LOGGER.error(
                "NeoSmartBlinds calibration: failed to open '%s'", self._blind_code
            )
            return

        # Brief pause so the open command finishes before we start timing
        await asyncio.sleep(0.3)
        self._cal_state["started_at"] = time.monotonic()
        self._cal_state["calibrating"] = True
        _LOGGER.info("NeoSmartBlinds calibration: timer started for '%s'.", self._blind_code)


# ─── Calibration: Mark Closed ─────────────────────────────────────────────────

class NeoCalibrationMarkClosedButton(ButtonEntity):
    """Press the moment the blind finishes closing — saves the measured close_time.

    After pressing, close_time is:
      • Saved to the config entry (persists across restarts)
      • Applied immediately to the live cover entity (no restart needed)
      • Fired as a 'neosmartblinds_calibration_complete' HA event
    """

    _attr_icon = "mdi:timer-check-outline"

    def __init__(
        self,
        blind_code: str,
        blind_name: str,
        unique_base: str,
        cal_state: dict,
        device_info: DeviceInfo,
        config_entry,
    ) -> None:
        self._blind_code = blind_code
        self._cal_state = cal_state
        self._config_entry = config_entry
        self._unique_base = unique_base
        self._attr_name = f"{blind_name} Mark as Closed"
        self._attr_unique_id = f"{unique_base}_cal_mark"
        self._attr_device_info = device_info

    async def async_press(self) -> None:
        """Record elapsed time as close_time and persist it."""
        if not self._cal_state.get("calibrating") or self._cal_state.get("started_at") is None:
            _LOGGER.warning(
                "NeoSmartBlinds '%s': 'Mark as Closed' pressed without a running "
                "calibration. Press 'Start Calibration' first.",
                self._blind_code,
            )
            return

        elapsed = time.monotonic() - self._cal_state["started_at"]
        self._cal_state["calibrating"] = False
        self._cal_state["started_at"] = None
        close_time = round(elapsed, 1)

        _LOGGER.info(
            "NeoSmartBlinds calibration: '%s' close_time = %.1fs",
            self._blind_code, close_time,
        )

        # ── Persist to config entry (survives HA restart) ─────────────────────
        blinds = list(self._config_entry.data.get(CONF_BLINDS, []))
        for i, cfg in enumerate(blinds):
            if cfg.get(CONF_BLIND_CODE) == self._blind_code:
                blinds[i] = {**cfg, CONF_CLOSE_TIME: close_time}
                break

        self.hass.config_entries.async_update_entry(
            self._config_entry,
            data={**self._config_entry.data, CONF_BLINDS: blinds},
        )

        # ── Update live cover entity immediately (no restart needed) ──────────
        component = self.hass.data.get("entity_components", {}).get("cover")
        if component:
            for entity in component.entities:
                if (
                    hasattr(entity, "set_close_time")
                    and hasattr(entity, "_blind_code")
                    and entity._blind_code == self._blind_code
                ):
                    entity.set_close_time(close_time)
                    _LOGGER.info(
                        "NeoSmartBlinds calibration: live cover entity updated "
                        "for '%s'.", self._blind_code
                    )
                    break

        # ── Fire event for automations ────────────────────────────────────────
        self.hass.bus.async_fire(
            f"{DOMAIN}_calibration_complete",
            {"blind_code": self._blind_code, "close_time": close_time},
        )

        _LOGGER.info(
            "NeoSmartBlinds calibration complete for '%s': close_time=%.1fs saved. "
            "Position slider is now active (set percent_support=2 in options if needed).",
            self._blind_code, close_time,
        )

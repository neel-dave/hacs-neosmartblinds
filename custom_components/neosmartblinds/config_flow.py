"""Config flow — supports local hub (TCP/HTTP) and cloud OAuth 2.1 (PKCE)."""
from __future__ import annotations

import re
import time
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.network import get_url

from .const import (
    CLOUD_AUTH_URL,
    CONF_ACCESS_TOKEN,
    CONF_ACCOUNT_ID,
    CONF_BLIND_CODE,
    CONF_BLINDS,
    CONF_CLIENT_ID,
    CONF_CLOSE_TIME,
    CONF_CONTROL_MODE,
    CONF_HUB_ID,
    CONF_MOTOR_CODE,
    CONF_PERCENT_SUPPORT,
    CONF_PROTOCOL,
    CONF_RAIL,
    CONF_REFRESH_TOKEN,
    CONF_RETRIES,
    CONF_SCENE_ID,
    CONF_SCENE_NAME,
    CONF_SCENES,
    CONF_START_POSITION,
    CONF_TOKEN_EXPIRY,
    CONTROL_MODE_CLOUD,
    CONTROL_MODE_LOCAL,
    DEFAULT_CLOSE_TIME,
    DEFAULT_PERCENT_SUPPORT,
    DEFAULT_PORT_TCP,
    DEFAULT_PROTOCOL,
    DEFAULT_RAIL,
    DEFAULT_RETRIES,
    DEFAULT_START_POSITION,
    DOMAIN,
    OAUTH_CLIENT_ID,
    OAUTH_REDIRECT_URI,
    PROTOCOL_HTTP,
    PROTOCOL_TCP,
)
from .cloud_api import NeoCloudAuth
from .neo_hub import NeoHub

BLIND_CODE_RE = re.compile(r"^\d{1,3}\.\d{1,3}-\d{1,2}$")


class NeoSmartBlindsConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Multi-step config flow supporting local hub and cloud OAuth 2.1."""

    VERSION = 2

    def __init__(self) -> None:
        self._mode: str = CONTROL_MODE_LOCAL
        self._hub_config: dict = {}
        self._cloud_config: dict = {}
        self._blinds: list = []
        self._scenes: list = []
        self._pkce_verifier: str = ""
        self._pkce_challenge: str = ""
        self._discovered_blinds: list = []
        self._discovered_scenes: list = []

    # ─── Step 1: choose mode ─────────────────────────────────────────────────

    async def async_step_user(self, user_input=None) -> FlowResult:
        """Ask the user to choose local or cloud control."""
        if user_input is not None:
            self._mode = user_input[CONF_CONTROL_MODE]
            if self._mode == CONTROL_MODE_CLOUD:
                return await self.async_step_cloud_auth()
            return await self.async_step_local_hub()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_CONTROL_MODE, default=CONTROL_MODE_LOCAL): vol.In(
                        {
                            CONTROL_MODE_LOCAL: "Local Hub (TCP/HTTP — fastest, no internet required)",
                            CONTROL_MODE_CLOUD: "Cloud (OAuth 2.1 — works remotely, auto-discovers blinds)",
                        }
                    )
                }
            ),
        )

    # ─── Local flow ──────────────────────────────────────────────────────────

    async def async_step_local_hub(self, user_input=None) -> FlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            hub_id = user_input[CONF_HUB_ID].strip()
            if len(hub_id) < 8 or len(hub_id) > 32:
                errors[CONF_HUB_ID] = "invalid_hub_id"
            else:
                protocol = user_input[CONF_PROTOCOL]
                port = user_input.get(CONF_PORT) or (
                    DEFAULT_PORT_TCP if protocol == PROTOCOL_TCP else 8838
                )
                hub = NeoHub(
                    host=user_input[CONF_HOST],
                    hub_id=hub_id,
                    protocol=protocol,
                    port=port,
                    retries=user_input.get(CONF_RETRIES, DEFAULT_RETRIES),
                )
                if not await hub.async_test_connection():
                    errors["base"] = "cannot_connect"
                else:
                    await self.async_set_unique_id(hub_id)
                    self._abort_if_unique_id_configured()
                    self._hub_config = {
                        CONF_HOST: user_input[CONF_HOST],
                        CONF_HUB_ID: hub_id,
                        CONF_PROTOCOL: protocol,
                        CONF_PORT: port,
                        CONF_RETRIES: user_input.get(CONF_RETRIES, DEFAULT_RETRIES),
                        CONF_CONTROL_MODE: CONTROL_MODE_LOCAL,
                    }
                    return await self.async_step_blind()

        return self.async_show_form(
            step_id="local_hub",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST): str,
                    vol.Required(CONF_HUB_ID): str,
                    vol.Required(CONF_PROTOCOL, default=DEFAULT_PROTOCOL): vol.In(
                        [PROTOCOL_TCP, PROTOCOL_HTTP]
                    ),
                    vol.Optional(CONF_PORT, default=DEFAULT_PORT_TCP): int,
                    vol.Optional(CONF_RETRIES, default=DEFAULT_RETRIES): vol.All(
                        int, vol.Range(min=1, max=10)
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_blind(self, user_input=None) -> FlowResult:
        """Add blinds one by one (local mode)."""
        errors: dict[str, str] = {}

        if user_input is not None:
            if user_input.get("done"):
                return await self.async_step_scene()
            code = user_input.get(CONF_BLIND_CODE, "").strip()
            if not BLIND_CODE_RE.match(code):
                errors[CONF_BLIND_CODE] = "invalid_blind_code"
            else:
                self._blinds.append(
                    {
                        CONF_NAME: user_input[CONF_NAME].strip(),
                        CONF_BLIND_CODE: code,
                        # close_time=0 means unknown — calibration button will set it
                        CONF_CLOSE_TIME: user_input.get(CONF_CLOSE_TIME, 0),
                        CONF_MOTOR_CODE: user_input.get(CONF_MOTOR_CODE, "").strip(),
                        CONF_RAIL: user_input.get(CONF_RAIL, DEFAULT_RAIL),
                        # Default to 0 (no position tracking) — works without close_time
                        CONF_PERCENT_SUPPORT: user_input.get(
                            CONF_PERCENT_SUPPORT, DEFAULT_PERCENT_SUPPORT
                        ),
                        CONF_START_POSITION: user_input.get(
                            CONF_START_POSITION, DEFAULT_START_POSITION
                        ),
                    }
                )
                return await self.async_step_blind()

        return self.async_show_form(
            step_id="blind",
            data_schema=vol.Schema(
                {
                    vol.Optional("done", default=False): bool,
                    vol.Optional(CONF_NAME, default=""): str,
                    vol.Optional(CONF_BLIND_CODE, default=""): str,
                    # close_time is optional — leave at 0 to use calibration button later
                    vol.Optional(CONF_CLOSE_TIME, default=0): int,
                    vol.Optional(CONF_MOTOR_CODE, default=""): str,
                    vol.Optional(CONF_RAIL, default=DEFAULT_RAIL): vol.In([1, 2]),
                    vol.Optional(
                        CONF_PERCENT_SUPPORT, default=DEFAULT_PERCENT_SUPPORT
                    ): vol.In([0, 1, 2]),
                    vol.Optional(
                        CONF_START_POSITION, default=DEFAULT_START_POSITION
                    ): vol.All(int, vol.Range(min=0, max=100)),
                }
            ),
            errors=errors,
            description_placeholders={"count": str(len(self._blinds))},
        )

    async def async_step_scene(self, user_input=None) -> FlowResult:
        """Optionally add scenes (local mode)."""
        if user_input is not None:
            if user_input.get("done"):
                return self._create_local_entry()
            sid = user_input.get(CONF_SCENE_ID, "").strip()
            sname = user_input.get(CONF_SCENE_NAME, "").strip()
            if sid and sname:
                self._scenes.append(
                    {CONF_SCENE_ID: sid, CONF_SCENE_NAME: sname}
                )
            return await self.async_step_scene()

        return self.async_show_form(
            step_id="scene",
            data_schema=vol.Schema(
                {
                    vol.Optional("done", default=False): bool,
                    vol.Optional(CONF_SCENE_NAME, default=""): str,
                    vol.Optional(CONF_SCENE_ID, default=""): str,
                }
            ),
        )

    def _create_local_entry(self) -> FlowResult:
        host = self._hub_config[CONF_HOST]
        return self.async_create_entry(
            title=f"NeoSmartBlinds Local ({host})",
            data={**self._hub_config, "blinds": self._blinds, "scenes": self._scenes},
        )

    # ─── Cloud OAuth 2.1 flow ────────────────────────────────────────────────

    async def async_step_cloud_auth(self, user_input=None) -> FlowResult:
        """Redirect user to NeoSmartBlinds OAuth 2.1 authorize endpoint."""
        self._pkce_verifier, self._pkce_challenge = NeoCloudAuth.get_pkce_pair()

        auth_url = (
            f"{CLOUD_AUTH_URL}"
            f"?response_type=code"
            f"&client_id={OAUTH_CLIENT_ID}"
            f"&redirect_uri={OAUTH_REDIRECT_URI}"
            f"&code_challenge={self._pkce_challenge}"
            f"&code_challenge_method=S256"
            f"&scope=blinds:read blinds:write schedules:read schedules:write"
        )

        return self.async_external_step(step_id="cloud_auth", url=auth_url)

    async def async_step_cloud_auth_external(self, user_input=None) -> FlowResult:
        """Handle the OAuth redirect back from NeoSmartBlinds."""
        code = user_input.get("code") if user_input else None
        if not code:
            return self.async_abort(reason="oauth_error")

        try:
            token_data = await NeoCloudAuth.async_exchange_code(
                code, self._pkce_verifier
            )
        except Exception:  # pylint: disable=broad-except
            return self.async_abort(reason="oauth_token_error")

        access_token = token_data.get("access_token", "")
        refresh_token = token_data.get("refresh_token", "")
        expires_in = token_data.get("expires_in", 3600)
        expires_at = time.time() + expires_in

        if not access_token:
            return self.async_abort(reason="oauth_token_error")

        self._cloud_config = {
            CONF_CONTROL_MODE: CONTROL_MODE_CLOUD,
            CONF_ACCESS_TOKEN: access_token,
            CONF_REFRESH_TOKEN: refresh_token,
            CONF_TOKEN_EXPIRY: expires_at,
            CONF_CLIENT_ID: OAUTH_CLIENT_ID,
            CONF_RETRIES: DEFAULT_RETRIES,
        }

        return self.async_external_step_done(next_step_id="cloud_discover")

    async def async_step_cloud_discover(self, user_input=None) -> FlowResult:
        """Discover account, controllers, blinds and scenes from cloud."""
        from .cloud_api import NeoCloudAPI

        cfg = self._cloud_config

        async def _noop_update(*args):
            pass

        auth = NeoCloudAuth(
            access_token=cfg[CONF_ACCESS_TOKEN],
            refresh_token=cfg[CONF_REFRESH_TOKEN],
            expires_at=cfg[CONF_TOKEN_EXPIRY],
            update_callback=_noop_update,
        )
        api = NeoCloudAPI(auth)

        try:
            account = await api.async_get_account()
            account_id = account.get("id", account.get("account_id", "unknown"))
            controllers = await api.async_get_controllers()
        except Exception:  # pylint: disable=broad-except
            return self.async_abort(reason="cloud_discovery_failed")

        await self.async_set_unique_id(f"cloud_{account_id}")
        self._abort_if_unique_id_configured()

        self._cloud_config[CONF_ACCOUNT_ID] = account_id

        # Gather blinds and scenes from first controller (extend for multi-hub)
        if controllers:
            ctrl_id = controllers[0].get("id", "")
            self._cloud_config["controller_id"] = ctrl_id
            self._discovered_blinds = await api.async_get_blinds(ctrl_id)
            self._discovered_scenes = await api.async_get_scenes(ctrl_id)

        return self.async_create_entry(
            title=f"NeoSmartBlinds Cloud ({account.get('email', account_id)})",
            data={
                **self._cloud_config,
                "discovered_blinds": self._discovered_blinds,
                "discovered_scenes": self._discovered_scenes,
            },
        )

    @staticmethod
    def async_get_options_flow(config_entry):
        return NeoSmartBlindsOptionsFlow(config_entry)


class NeoSmartBlindsOptionsFlow(config_entries.OptionsFlow):
    """Allow changing retries and protocol after setup."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self.config_entry = config_entry

    async def async_step_init(self, user_input=None) -> FlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        mode = self.config_entry.data.get(CONF_CONTROL_MODE, CONTROL_MODE_LOCAL)
        schema_fields: dict = {
            vol.Optional(
                CONF_RETRIES,
                default=self.config_entry.data.get(CONF_RETRIES, DEFAULT_RETRIES),
            ): vol.All(int, vol.Range(min=1, max=10))
        }
        if mode == CONTROL_MODE_LOCAL:
            schema_fields[vol.Optional(
                CONF_PROTOCOL,
                default=self.config_entry.data.get(CONF_PROTOCOL, DEFAULT_PROTOCOL),
            )] = vol.In([PROTOCOL_TCP, PROTOCOL_HTTP])

        return self.async_show_form(
            step_id="init", data_schema=vol.Schema(schema_fields)
        )

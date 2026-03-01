"""NeoSmartBlinds Cloud API — OAuth 2.1 PKCE authentication & control.

When NeoSmartBlinds finalises their OAuth 2.1 implementation you will need to:
  1. Update CLOUD_TOKEN_URL / CLOUD_AUTH_URL in const.py with official values.
  2. Update OAUTH_CLIENT_ID in const.py with the client ID they issue.
  3. Verify the API endpoint paths (/v1/...) match their published spec.

The architecture here uses the standard HA OAuth2 session pattern so swapping
in the real endpoints is a one-line change.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import time
from typing import Any, Optional

import aiohttp

from .const import (
    CLOUD_API_URL,
    CLOUD_TOKEN_URL,
    OAUTH_CLIENT_ID,
    OAUTH_REDIRECT_URI,
    TOKEN_REFRESH_MARGIN,
)

_LOGGER = logging.getLogger(__name__)

CLOUD_TIMEOUT = aiohttp.ClientTimeout(total=10)


def _generate_pkce() -> tuple[str, str]:
    """Generate PKCE code_verifier and code_challenge (S256)."""
    verifier = base64.urlsafe_b64encode(os.urandom(40)).rstrip(b"=").decode()
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    return verifier, challenge


class NeoCloudAuth:
    """Handles OAuth 2.1 PKCE token lifecycle for the NeoSmartBlinds cloud."""

    def __init__(
        self,
        access_token: str,
        refresh_token: str,
        expires_at: float,
        update_callback,  # async callable(access_token, refresh_token, expires_at)
    ) -> None:
        self._access_token = access_token
        self._refresh_token = refresh_token
        self._expires_at = expires_at
        self._update_callback = update_callback
        self._lock = asyncio.Lock()

    @property
    def access_token(self) -> str:
        return self._access_token

    def is_expired(self) -> bool:
        return time.time() > (self._expires_at - TOKEN_REFRESH_MARGIN)

    async def async_ensure_valid(self) -> bool:
        """Refresh the token if it's close to expiry. Returns False on failure."""
        if not self.is_expired():
            return True
        async with self._lock:
            if not self.is_expired():
                return True  # Another coroutine refreshed it while we waited
            return await self._refresh()

    async def _refresh(self) -> bool:
        payload = {
            "grant_type": "refresh_token",
            "refresh_token": self._refresh_token,
            "client_id": OAUTH_CLIENT_ID,
        }
        try:
            async with aiohttp.ClientSession(timeout=CLOUD_TIMEOUT) as session:
                async with session.post(CLOUD_TOKEN_URL, data=payload) as resp:
                    if resp.status != 200:
                        _LOGGER.error(
                            "NeoSmartBlinds cloud token refresh failed: HTTP %s", resp.status
                        )
                        return False
                    data = await resp.json()
                    self._access_token = data["access_token"]
                    self._refresh_token = data.get("refresh_token", self._refresh_token)
                    self._expires_at = time.time() + data.get("expires_in", 3600)
                    await self._update_callback(
                        self._access_token, self._refresh_token, self._expires_at
                    )
                    _LOGGER.debug("NeoSmartBlinds cloud token refreshed successfully")
                    return True
        except Exception as exc:  # pylint: disable=broad-except
            _LOGGER.error("NeoSmartBlinds cloud token refresh error: %s", exc)
            return False

    @staticmethod
    def get_pkce_pair() -> tuple[str, str]:
        """Return (code_verifier, code_challenge) for the OAuth authorize step."""
        return _generate_pkce()

    @staticmethod
    async def async_exchange_code(code: str, code_verifier: str) -> dict[str, Any]:
        """Exchange an authorization code for tokens. Returns token dict."""
        payload = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": OAUTH_REDIRECT_URI,
            "client_id": OAUTH_CLIENT_ID,
            "code_verifier": code_verifier,
        }
        async with aiohttp.ClientSession(timeout=CLOUD_TIMEOUT) as session:
            async with session.post(CLOUD_TOKEN_URL, data=payload) as resp:
                resp.raise_for_status()
                return await resp.json()


class NeoCloudAPI:
    """Calls the NeoSmartBlinds cloud REST API using an OAuth token."""

    def __init__(self, auth: NeoCloudAuth, retries: int = 3) -> None:
        self._auth = auth
        self._retries = retries

    # ─── Discovery ───────────────────────────────────────────────────────────

    async def async_get_account(self) -> dict[str, Any]:
        """Fetch account info (includes controller list)."""
        return await self._get("/account")

    async def async_get_controllers(self) -> list[dict[str, Any]]:
        """Return list of controllers/hubs."""
        data = await self._get("/controllers")
        return data.get("controllers", data if isinstance(data, list) else [])

    async def async_get_blinds(self, controller_id: str) -> list[dict[str, Any]]:
        """Return blinds for a controller."""
        data = await self._get(f"/controllers/{controller_id}/blinds")
        return data.get("blinds", data if isinstance(data, list) else [])

    async def async_get_scenes(self, controller_id: str) -> list[dict[str, Any]]:
        """Return scenes for a controller."""
        data = await self._get(f"/controllers/{controller_id}/scenes")
        return data.get("scenes", data if isinstance(data, list) else [])

    async def async_get_schedules(self, controller_id: str) -> list[dict[str, Any]]:
        """Return schedules for a controller."""
        data = await self._get(f"/controllers/{controller_id}/schedules")
        return data.get("schedules", data if isinstance(data, list) else [])

    # ─── Control ─────────────────────────────────────────────────────────────

    async def async_send_blind_command(
        self, controller_id: str, blind_id: str, command: str
    ) -> bool:
        """Send a command to a blind via the cloud API."""
        return await self._post_command(
            f"/controllers/{controller_id}/blinds/{blind_id}/command",
            {"command": command},
        )

    async def async_activate_scene(self, controller_id: str, scene_id: str) -> bool:
        """Activate a scene via cloud."""
        return await self._post_command(
            f"/controllers/{controller_id}/scenes/{scene_id}/activate", {}
        )

    async def async_set_schedule_enabled(
        self, controller_id: str, schedule_id: str, enabled: bool
    ) -> bool:
        """Enable or disable a schedule."""
        return await self._post_command(
            f"/controllers/{controller_id}/schedules/{schedule_id}",
            {"enabled": enabled},
            method="PATCH",
        )

    # ─── HTTP helpers ─────────────────────────────────────────────────────────

    async def _headers(self) -> dict[str, str]:
        await self._auth.async_ensure_valid()
        return {
            "Authorization": f"Bearer {self._auth.access_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    async def _get(self, path: str) -> dict[str, Any]:
        headers = await self._headers()
        for attempt in range(1, self._retries + 1):
            try:
                async with aiohttp.ClientSession(timeout=CLOUD_TIMEOUT) as session:
                    async with session.get(
                        f"{CLOUD_API_URL}{path}", headers=headers
                    ) as resp:
                        if resp.status == 401:
                            # Token may have been revoked
                            _LOGGER.warning("NeoSmartBlinds cloud: 401 on GET %s", path)
                            return {}
                        resp.raise_for_status()
                        return await resp.json()
            except Exception as exc:  # pylint: disable=broad-except
                _LOGGER.warning(
                    "NeoSmartBlinds cloud GET %s attempt %d/%d: %s",
                    path, attempt, self._retries, exc,
                )
                if attempt < self._retries:
                    await asyncio.sleep(0.5 * attempt)
        return {}

    async def _post_command(
        self, path: str, payload: dict, method: str = "POST"
    ) -> bool:
        headers = await self._headers()
        for attempt in range(1, self._retries + 1):
            try:
                async with aiohttp.ClientSession(timeout=CLOUD_TIMEOUT) as session:
                    req = getattr(session, method.lower())
                    async with req(
                        f"{CLOUD_API_URL}{path}",
                        headers=headers,
                        json=payload,
                    ) as resp:
                        if resp.status in (200, 201, 204):
                            return True
                        if resp.status == 401:
                            _LOGGER.warning(
                                "NeoSmartBlinds cloud: 401 on %s %s", method, path
                            )
                            return False
                        _LOGGER.warning(
                            "NeoSmartBlinds cloud: unexpected HTTP %s on %s %s",
                            resp.status, method, path,
                        )
            except Exception as exc:  # pylint: disable=broad-except
                _LOGGER.warning(
                    "NeoSmartBlinds cloud %s %s attempt %d/%d: %s",
                    method, path, attempt, self._retries, exc,
                )
            if attempt < self._retries:
                await asyncio.sleep(0.5 * attempt)
        return False

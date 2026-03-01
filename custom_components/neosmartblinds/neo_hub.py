"""NeoSmartBlinds Local Hub — reliable TCP/HTTP communication with retry."""
from __future__ import annotations

import asyncio
import logging
from typing import Optional

import aiohttp

_LOGGER = logging.getLogger(__name__)

CMD_UP = "up"
CMD_DOWN = "dn"
CMD_STOP = "sp"
CMD_FAV1 = "gp"
CMD_FAV2 = "g2"
CMD_MICRO_UP = "mu"
CMD_MICRO_DOWN = "md"
CMD_POS = "pd"

HTTP_PORT = 8838
TCP_PORT = 8839

RETRY_DELAY = 0.5
TCP_TIMEOUT = 3.0
HTTP_TIMEOUT = 5.0


class NeoHub:
    """Manages local communication with a NeoSmartBlinds hub."""

    def __init__(
        self,
        host: str,
        hub_id: str,
        protocol: str = "tcp",
        port: Optional[int] = None,
        retries: int = 3,
    ) -> None:
        self.host = host
        self.hub_id = hub_id
        self.protocol = protocol.lower()
        self.port = port or (TCP_PORT if self.protocol == "tcp" else HTTP_PORT)
        self.retries = retries

    # ─── Public command methods ──────────────────────────────────────────────

    async def async_send_command(
        self, blind_code: str, command: str, motor_code: str = ""
    ) -> bool:
        for attempt in range(1, self.retries + 1):
            try:
                ok = await (
                    self._send_tcp(blind_code, command, motor_code)
                    if self.protocol == "tcp"
                    else self._send_http(blind_code, command, motor_code)
                )
                if ok:
                    if attempt > 1:
                        _LOGGER.info(
                            "NeoSmartBlinds local: '%s' → '%s' succeeded on attempt %d",
                            command, blind_code, attempt,
                        )
                    return True
            except Exception as exc:  # pylint: disable=broad-except
                _LOGGER.warning(
                    "NeoSmartBlinds local attempt %d/%d failed ('%s' → '%s'): %s",
                    attempt, self.retries, command, blind_code, exc,
                )
            if attempt < self.retries:
                await asyncio.sleep(RETRY_DELAY * attempt)

        _LOGGER.error(
            "NeoSmartBlinds local: all %d attempts failed for '%s' → '%s'",
            self.retries, command, blind_code,
        )
        return False

    async def async_send_scene(self, scene_id: str) -> bool:
        raw = f"sc{scene_id}"
        for attempt in range(1, self.retries + 1):
            try:
                ok = await (
                    self._send_tcp_raw(raw)
                    if self.protocol == "tcp"
                    else self._send_http_raw(
                        f"http://{self.host}:{self.port}/neo/v1/transmit"
                        f"?id={self.hub_id}&command={raw}"
                    )
                )
                if ok:
                    return True
            except Exception as exc:  # pylint: disable=broad-except
                _LOGGER.warning(
                    "NeoSmartBlinds local scene attempt %d/%d: %s", attempt, self.retries, exc
                )
            if attempt < self.retries:
                await asyncio.sleep(RETRY_DELAY * attempt)
        return False

    async def async_test_connection(self) -> bool:
        try:
            if self.protocol == "tcp":
                _, writer = await asyncio.wait_for(
                    asyncio.open_connection(self.host, self.port), timeout=TCP_TIMEOUT
                )
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception:  # pylint: disable=broad-except
                    pass
            else:
                url = f"http://{self.host}:{self.port}/neo/v1/info?id={self.hub_id}"
                timeout = aiohttp.ClientTimeout(total=HTTP_TIMEOUT)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.get(url):
                        pass
            return True
        except Exception:  # pylint: disable=broad-except
            return False

    # ─── Private helpers ─────────────────────────────────────────────────────

    def _build_tcp_cmd(self, blind_code: str, command: str, motor_code: str) -> str:
        if motor_code:
            return f"!{self.hub_id}-{blind_code}-{command}-{motor_code};"
        return f"!{self.hub_id}-{blind_code}-{command};"

    async def _send_tcp(self, blind_code: str, command: str, motor_code: str) -> bool:
        return await self._send_tcp_raw(self._build_tcp_cmd(blind_code, command, motor_code))

    async def _send_tcp_raw(self, raw: str) -> bool:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), timeout=TCP_TIMEOUT
        )
        writer.write(raw.encode("utf-8"))
        await writer.drain()
        try:
            await asyncio.wait_for(reader.read(256), timeout=1.0)
        except asyncio.TimeoutError:
            pass
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:  # pylint: disable=broad-except
            pass
        return True

    async def _send_http(self, blind_code: str, command: str, motor_code: str) -> bool:
        if motor_code:
            url = (
                f"http://{self.host}:{self.port}/neo/v1/transmit"
                f"?id={self.hub_id}&command={blind_code}-{command}-{motor_code}"
            )
        else:
            url = (
                f"http://{self.host}:{self.port}/neo/v1/transmit"
                f"?id={self.hub_id}&command={blind_code}-{command}"
            )
        return await self._send_http_raw(url)

    async def _send_http_raw(self, url: str) -> bool:
        timeout = aiohttp.ClientTimeout(total=HTTP_TIMEOUT)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url) as resp:
                return resp.status == 200

"""Short, serialized connections to the machine."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from homeassistant.components.bluetooth import (
    async_ble_device_from_address,
    async_last_service_info,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, CONF_PIN
from homeassistant.core import HomeAssistant
from py_jura import JuraMachine, MachineNotFoundError

from .const import CONF_ARTICLE_NUMBER
from .presence import JuraPresence


class JuraConnection:
    """Opens one connection at a time and closes it right after use.

    An open connection keeps the J.O.E. app out and occupies a slot of the bluetooth
    adapter or proxy.
    """

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry[Any], presence: JuraPresence
    ) -> None:
        """Initialize the connection."""
        self._hass = hass
        self._address: str = entry.data[CONF_ADDRESS]
        self._article_number: int = entry.data[CONF_ARTICLE_NUMBER]
        self._pin: str | None = entry.data.get(CONF_PIN)
        self._presence = presence
        self._lock = asyncio.Lock()

    @asynccontextmanager
    async def session(self, limit: float | None = None) -> AsyncIterator[JuraMachine]:
        """Connect, yield the machine and disconnect.

        The limit in seconds covers connecting and using the machine, but not waiting for
        another session to end.
        """
        async with self._lock, asyncio.timeout(limit):
            ble_device = async_ble_device_from_address(
                self._hass, self._address, connectable=True
            )
            if ble_device is None:
                raise MachineNotFoundError("The machine is not in range")
            info = async_last_service_info(self._hass, self._address, connectable=True)
            machine = JuraMachine.from_ble_device(
                ble_device,
                info.advertisement if info is not None else None,
                pin=self._pin,
                article_number=self._article_number,
            )
            # Only an established connection proves that the machine is on: counting
            # attempts would let the polls keep a machine that is off alive forever.
            async with machine:
                with self._presence.connected():
                    yield machine

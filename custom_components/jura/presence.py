"""Detect from adverts whether the machine is switched on."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
import logging

from bluetooth_data_tools import monotonic_time_coarse
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_last_service_info,
    async_register_advertisement_callback,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later

from .const import PRESENCE_TIMEOUT

_LOGGER = logging.getLogger(__name__)


class JuraPresence:
    """Whether the machine is on.

    A machine advertises only while it is on and nothing is connected to it. Its
    adverts never change, so this listens to every single one: Home Assistant's
    other bluetooth callbacks and coordinators skip repeated adverts.
    """

    def __init__(self, hass: HomeAssistant, address: str) -> None:
        """Initialize the presence tracker."""
        self._hass = hass
        self._address = address
        self._listeners: list[Callable[[], None]] = []
        self._connections = 0
        self._stopped = False
        self._cancel_timeout: CALLBACK_TYPE | None = None
        self.is_on = False

    @callback
    def async_start(self) -> CALLBACK_TYPE:
        """Start listening; return a function that stops it."""
        timeout = PRESENCE_TIMEOUT.total_seconds()
        info = async_last_service_info(self._hass, self._address, connectable=True)
        if info is not None:
            remaining = timeout - (monotonic_time_coarse() - info.time)
            if remaining > 0:
                self._async_seen(remaining)
        cancel_adverts = async_register_advertisement_callback(
            self._hass, self._async_handle_advert, self._address
        )

        @callback
        def _stop() -> None:
            self._stopped = True
            cancel_adverts()
            self._async_cancel_timeout()

        return _stop

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Call listener whenever the machine is switched on or off.

        Listeners are called in the order they were added.
        """
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @contextmanager
    def connected(self) -> Iterator[None]:
        """Count an open connection as presence, because it silences the adverts."""
        self._connections += 1
        self._async_cancel_timeout()
        try:
            yield
        finally:
            self._connections -= 1
            if self.is_on and not self._stopped:
                self._async_seen()

    @callback
    def _async_handle_advert(self, _info: BluetoothServiceInfoBleak) -> None:
        self._async_seen()

    @callback
    def _async_seen(self, timeout: float = PRESENCE_TIMEOUT.total_seconds()) -> None:
        self._async_cancel_timeout()
        if not self._connections:
            self._cancel_timeout = async_call_later(
                self._hass, timeout, self._async_timed_out
            )
        self._async_set(True)

    @callback
    def _async_timed_out(self, _now: datetime) -> None:
        self._cancel_timeout = None
        self._async_set(False)

    @callback
    def _async_cancel_timeout(self) -> None:
        if self._cancel_timeout is not None:
            self._cancel_timeout()
            self._cancel_timeout = None

    @callback
    def _async_set(self, is_on: bool) -> None:
        if is_on is self.is_on:
            return
        self.is_on = is_on
        _LOGGER.debug("%s is %s", self._address, "on" if is_on else "off")
        for listener in list(self._listeners):
            listener()

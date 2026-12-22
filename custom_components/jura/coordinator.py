"""Coordinators for the JURA integration."""

from abc import abstractmethod
from dataclasses import dataclass
from datetime import timedelta
import logging
from typing import Self, override

from bleak.exc import BleakError
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailedUnreachable,
)
from py_jura import (
    InvalidPinError,
    JuraError,
    JuraMachine,
    MachineInfo,
    MachineStats,
    MaintenanceStats,
)

from .brewing import JuraBrewer
from .connection import JuraConnection
from .const import (
    DOMAIN,
    RETRY_INTERVAL,
    STATISTICS_INTERVAL,
    STATISTICS_TIMEOUT,
    STATUS_INTERVAL,
    STATUS_TIMEOUT,
)
from .presence import JuraPresence
from .status import JuraStatus, derive_status

_LOGGER = logging.getLogger(__name__)

type JuraConfigEntry = ConfigEntry[JuraRuntimeData]


@dataclass(frozen=True)
class JuraStatistics:
    """Everything that is slow to read and rarely changes."""

    counts: MachineStats
    maintenance: MaintenanceStats
    info: MachineInfo


class JuraCoordinator[DataT](DataUpdateCoordinator[DataT]):
    """Poll the machine in short sessions while it is on."""

    config_entry: JuraConfigEntry
    _interval: timedelta
    _timeout: float

    def __init__(
        self,
        hass: HomeAssistant,
        entry: JuraConfigEntry,
        presence: JuraPresence,
        connection: JuraConnection,
        name: str,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=f"{entry.title} {name}"
        )
        self._presence = presence
        self._connection = connection

    @callback
    def async_start(self) -> CALLBACK_TYPE:
        """Follow the machine being switched on and off."""
        self._async_presence_changed()
        return self._presence.async_add_listener(self._async_presence_changed)

    @callback
    def async_refresh_soon(self) -> None:
        """Read from the machine in the background."""
        # Not eagerly: the first advert is announced before Home Assistant stores the
        # device, so connecting right away would not find it.
        self.config_entry.async_create_background_task(
            self.hass,
            self.async_refresh(),
            f"{self.name} refresh",
            eager_start=False,
        )

    @callback
    def _async_presence_changed(self) -> None:
        if self._presence.is_on:
            self.update_interval = self._interval
            self.async_refresh_soon()
        else:
            self.update_interval = None
            self._async_unsub_refresh()
            self._async_switched_off()
            self.async_update_listeners()

    @callback
    def _async_switched_off(self) -> None:
        """Handle the machine being switched off."""

    @override
    async def _async_update_data(self) -> DataT:
        """Read from the machine."""
        try:
            async with self._connection.session(self._timeout) as machine:
                return await self._async_read(machine)
        except InvalidPinError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_pin"
            ) from err
        except (JuraError, BleakError, TimeoutError) as err:
            # Expected at every switch-off and when the J.O.E. app connects, so this is
            # not logged as an error
            raise UpdateFailedUnreachable(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"error": str(err) or type(err).__name__},
                # While off, a leftover delay would cause an extra read at switch-on
                retry_after=RETRY_INTERVAL.total_seconds()
                if self._presence.is_on
                else None,
            ) from err

    @abstractmethod
    async def _async_read(self, machine: JuraMachine) -> DataT:
        """Read the coordinator's data from a connected machine."""


class JuraStatusCoordinator(JuraCoordinator[JuraStatus]):
    """Reads what the machine is doing or needs."""

    _interval = STATUS_INTERVAL
    _timeout = STATUS_TIMEOUT
    # Last raw reading, for diagnostics
    alerts: tuple[str, ...] = ()
    progress_state: int | None = None

    @callback
    @override
    def _async_switched_off(self) -> None:
        # Otherwise the old status would show up again at the next switch-on
        self.data = None  # type: ignore[assignment]

    @override
    async def _async_read(self, machine: JuraMachine) -> JuraStatus:
        status = await machine.get_status()
        if not status.initialized:
            # Its alerts mean nothing yet; showing them would claim it is ready
            raise UpdateFailedUnreachable(
                translation_domain=DOMAIN, translation_key="machine_starting"
            )
        alerts = status.alerts
        progress = await machine.get_progress()
        self.alerts = tuple(alert.key for alert in alerts)
        self.progress_state = progress.state
        _LOGGER.debug("Alerts %s, progress 0x%02X", self.alerts, progress.state)
        return derive_status(alerts, progress)


class JuraStatisticsCoordinator(JuraCoordinator[JuraStatistics]):
    """Reads drink counts, maintenance and firmware versions."""

    _interval = STATISTICS_INTERVAL
    _timeout = STATISTICS_TIMEOUT

    @override
    async def _async_read(self, machine: JuraMachine) -> JuraStatistics:
        return JuraStatistics(
            counts=await machine.get_stats(),
            maintenance=await machine.get_maintenance(),
            info=await machine.get_about(),
        )


@dataclass(frozen=True)
class JuraRuntimeData:
    """Everything that belongs to a loaded config entry."""

    presence: JuraPresence
    connection: JuraConnection
    brewer: JuraBrewer
    status: JuraStatusCoordinator
    statistics: JuraStatisticsCoordinator

    @classmethod
    def create(cls, hass: HomeAssistant, entry: JuraConfigEntry) -> Self:
        """Create the objects without starting them."""
        presence = JuraPresence(hass, entry.data[CONF_ADDRESS])
        connection = JuraConnection(hass, entry, presence)
        return cls(
            presence=presence,
            connection=connection,
            brewer=JuraBrewer(hass, connection),
            status=JuraStatusCoordinator(hass, entry, presence, connection, "status"),
            statistics=JuraStatisticsCoordinator(
                hass, entry, presence, connection, "statistics"
            ),
        )

    @callback
    def async_start(self) -> CALLBACK_TYPE:
        """Start following the machine; return a function that stops it."""
        stop_functions = [
            self.presence.async_start(),
            # The status comes first because it is quick to read
            self.status.async_start(),
            self.statistics.async_start(),
        ]

        @callback
        def _stop() -> None:
            for stop in reversed(stop_functions):
                stop()

        return _stop

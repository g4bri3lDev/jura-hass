"""Start a drink and follow it until it is done."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
import logging

from bleak.exc import BleakError
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from py_jura import (
    InvalidPinError,
    JuraError,
    JuraMachine,
    MachineBlockedError,
    Product,
    Temperature,
)

from .connection import JuraConnection
from .const import BREW_TIMEOUT, DOMAIN, PROGRESS_INTERVAL, START_TIMEOUT
from .status import JuraStatus, derive_status

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class BrewOptions:
    """Settings of a drink; None uses the machine's default."""

    strength: int | None = None
    water: int | None = None
    milk: int | None = None
    milk_break: int | None = None
    temperature: Temperature | None = None


class JuraBrewer:
    """Brews one drink at a time over a single connection."""

    def __init__(self, hass: HomeAssistant, connection: JuraConnection) -> None:
        """Initialize the brewer."""
        self._hass = hass
        self._connection = connection
        self.is_brewing = False

    async def async_brew(
        self,
        product: Product,
        options: BrewOptions,
        accepted: asyncio.Future[None],
        on_status: Callable[[JuraStatus], None],
    ) -> bool:
        """Brew a drink; return whether it could be followed to its end.

        `accepted` is resolved once the machine takes the order, or receives the error.
        """
        self.is_brewing = True
        try:
            async with self._connection.session(BREW_TIMEOUT) as machine:
                await machine.brew(
                    product,
                    strength=options.strength,
                    water_ml=options.water,
                    # py-jura calls these ml, but the machine takes seconds
                    milk_ml=options.milk,
                    milk_break_ml=options.milk_break,
                    temperature=options.temperature,
                )
                if not accepted.done():
                    accepted.set_result(None)
                await self._async_follow(machine, on_status)
        except (JuraError, BleakError, TimeoutError, ValueError) as err:
            if accepted.done():
                _LOGGER.debug("Stopped following the drink: %s", err)
            else:
                error = _translate(err)
                error.__cause__ = err
                accepted.set_exception(error)
            return False
        finally:
            self.is_brewing = False
            if not accepted.done():  # cancelled, because the config entry is unloaded
                accepted.set_exception(_translate(TimeoutError("cancelled")))
        return True

    async def _async_follow(
        self, machine: JuraMachine, on_status: Callable[[JuraStatus], None]
    ) -> None:
        started = False
        give_up_at = self._hass.loop.time() + START_TIMEOUT
        while True:
            await asyncio.sleep(PROGRESS_INTERVAL)
            alerts = (await machine.get_status()).alerts
            progress = await machine.get_progress()
            on_status(derive_status(alerts, progress))
            if progress.is_done:
                return
            if not progress.is_idle:
                started = True
            elif started or self._hass.loop.time() > give_up_at:
                return


def _translate(err: Exception) -> HomeAssistantError:
    if isinstance(err, MachineBlockedError):
        alerts = ", ".join(alert.key.replace("_", " ") for alert in err.alerts)
        return HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="machine_blocked",
            translation_placeholders={"alerts": alerts},
        )
    if isinstance(err, InvalidPinError):
        return HomeAssistantError(
            translation_domain=DOMAIN, translation_key="invalid_pin"
        )
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key="command_failed",
        translation_placeholders={"error": str(err) or type(err).__name__},
    )

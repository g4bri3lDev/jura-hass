"""Start a drink and follow it until it is done."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, auto
import logging

from bleak.exc import BleakError
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from py_jura import (
    InvalidPinError,
    JuraError,
    JuraMachine,
    MachineBlockedError,
    MachineNotReadyError,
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


class BrewResult(Enum):
    """What became of an order."""

    NOT_SENT = auto()
    LOST = auto()  # sent, but the drink could not be followed to its end
    FOLLOWED = auto()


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
    ) -> BrewResult:
        """Brew a drink and follow it to its end.

        `accepted` is resolved once the machine takes the order, or receives the error.
        Cancelling it withdraws the order, as long as it was not sent yet.
        """
        self.is_brewing = True
        result = BrewResult.NOT_SENT
        try:
            async with self._connection.session(BREW_TIMEOUT) as machine:
                progress = await machine.get_progress()
                if not progress.is_idle and not progress.is_done:
                    raise _error("already_brewing")
                if accepted.cancelled():
                    return result
                result = BrewResult.LOST
                await self._async_send(machine, product, options)
                if not accepted.done():
                    accepted.set_result(None)
                await self._async_follow(machine, on_status)
                result = BrewResult.FOLLOWED
        except MachineBlockedError as err:
            alerts = ", ".join(alert.key.replace("_", " ") for alert in err.alerts)
            _fail(accepted, _error("machine_blocked", alerts=alerts), err)
            result = BrewResult.NOT_SENT
        except InvalidPinError as err:
            _fail(accepted, _error("invalid_pin"), err)
        except MachineNotReadyError as err:
            _fail(accepted, _error("machine_starting"), err)
            result = BrewResult.NOT_SENT
        except HomeAssistantError as err:
            _fail(accepted, err, err.__cause__)
        except (JuraError, BleakError, TimeoutError, ValueError) as err:
            _LOGGER.debug("Stopped following the drink: %s", err)
            _fail(accepted, _command_failed(err), err)
        finally:
            self.is_brewing = False
            # Only left open if the config entry is unloaded
            _fail(accepted, _command_failed(TimeoutError("cancelled")), None)
        return result

    @staticmethod
    async def _async_send(
        machine: JuraMachine, product: Product, options: BrewOptions
    ) -> None:
        try:
            await machine.brew(
                product,
                strength=options.strength,
                water_ml=options.water,
                # py-jura calls these ml, but the machine takes seconds
                milk_ml=options.milk,
                milk_break_ml=options.milk_break,
                temperature=options.temperature,
            )
        except (BleakError, TimeoutError) as err:
            # The order may have arrived although its confirmation did not. Asking to
            # try again could make a second drink.
            raise _error("brew_uncertain") from err

    async def _async_follow(
        self, machine: JuraMachine, on_status: Callable[[JuraStatus], None]
    ) -> None:
        started = False
        give_up_at = self._hass.loop.time() + START_TIMEOUT
        while True:
            await asyncio.sleep(PROGRESS_INTERVAL)
            alerts = (await machine.get_status()).alerts
            progress = await machine.get_progress()
            finished = progress.is_idle or progress.is_done
            started = started or not finished
            # Until the drink starts, "done" is left over from the previous one
            if started or not progress.is_done:
                on_status(derive_status(alerts, progress))
            if finished and (started or self._hass.loop.time() > give_up_at):
                return


def _error(key: str, **placeholders: str) -> HomeAssistantError:
    return HomeAssistantError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders=placeholders or None,
    )


def _command_failed(err: Exception) -> HomeAssistantError:
    return _error("command_failed", error=str(err) or type(err).__name__)


def _fail(
    accepted: asyncio.Future[None],
    error: HomeAssistantError,
    cause: BaseException | None,
) -> None:
    """Report an error, unless the order was already accepted or withdrawn."""
    if not accepted.done():
        error.__cause__ = cause
        accepted.set_exception(error)

"""Actions for JURA."""

import asyncio
from typing import NoReturn

from homeassistant.const import ATTR_DEVICE_ID
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, service
import probatio
from py_jura import InvalidPinError, Product, Temperature
from py_jura.machines import MACHINES
from py_jura.products import ProductDefinition

from .brewing import BrewOptions, BrewResult
from .const import CONF_ARTICLE_NUMBER, DOMAIN
from .coordinator import JuraConfigEntry

SERVICE_BREW = "brew"

ATTR_PRODUCT = "product"
ATTR_STRENGTH = "strength"
ATTR_WATER = "water"
ATTR_MILK = "milk"
ATTR_MILK_BREAK = "milk_break"
ATTR_TEMPERATURE = "temperature"

BREW_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_DEVICE_ID): cv.string,
        probatio.Required(ATTR_PRODUCT): probatio.In(
            [product.name.lower() for product in Product]
        ),
        probatio.Optional(ATTR_STRENGTH): cv.positive_int,
        probatio.Optional(ATTR_WATER): cv.positive_int,
        probatio.Optional(ATTR_MILK): cv.positive_int,
        probatio.Optional(ATTR_MILK_BREAK): cv.positive_int,
        probatio.Optional(ATTR_TEMPERATURE): probatio.In(
            [temperature.name.lower() for temperature in Temperature]
        ),
    }
)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""
    hass.services.async_register(DOMAIN, SERVICE_BREW, _async_brew, schema=BREW_SCHEMA)


def _raise_invalid(
    definition: ProductDefinition, option: str, value: str | int, allowed: str | None
) -> NoReturn:
    """Raise for a value; `allowed` is None if the drink lacks the option."""
    placeholders = {
        "option": option.replace("_", " "),
        "product": definition.name,
        "value": str(value),
    }
    if allowed is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="option_not_supported",
            translation_placeholders=placeholders,
        )
    raise ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key="value_not_supported",
        translation_placeholders={**placeholders, "allowed": allowed},
    )


def _parse_options(call: ServiceCall, definition: ProductDefinition) -> BrewOptions:
    """Check the settings against what the machine supports for this drink."""
    if (strength := call.data.get(ATTR_STRENGTH)) is not None:
        values = definition.strength.values if definition.strength else ()
        if strength not in values:
            allowed = ", ".join(map(str, values)) or None
            _raise_invalid(definition, ATTR_STRENGTH, strength, allowed)

    for option, limits in (
        (ATTR_WATER, definition.water),
        (ATTR_MILK, definition.milk),
        (ATTR_MILK_BREAK, definition.milk_break),
    ):
        if (value := call.data.get(option)) is None:
            continue
        if limits is None:
            _raise_invalid(definition, option, value, None)
        elif not limits.min <= value <= limits.max:
            _raise_invalid(definition, option, value, f"{limits.min}-{limits.max}")

    temperature: Temperature | None = None
    if (name := call.data.get(ATTR_TEMPERATURE)) is not None:
        temperature = Temperature[name.upper()]
        options = definition.temperature.options if definition.temperature else ()
        if temperature not in options:
            allowed = ", ".join(option.name.lower() for option in options) or None
            _raise_invalid(definition, ATTR_TEMPERATURE, name, allowed)

    return BrewOptions(
        strength=strength,
        water=call.data.get(ATTR_WATER),
        milk=call.data.get(ATTR_MILK),
        milk_break=call.data.get(ATTR_MILK_BREAK),
        temperature=temperature,
    )


async def _async_brew(call: ServiceCall) -> None:
    """Order a drink; return once the machine accepted it."""
    hass = call.hass
    entry: JuraConfigEntry
    _, entry = service.async_get_device_and_config_entry(
        hass, DOMAIN, call.data[ATTR_DEVICE_ID]
    )
    runtime = entry.runtime_data
    product = Product[call.data[ATTR_PRODUCT].upper()]
    definition = MACHINES[entry.data[CONF_ARTICLE_NUMBER]].products.get(product)
    if definition is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="product_not_supported",
            translation_placeholders={
                "product": call.data[ATTR_PRODUCT],
                "machine": entry.title,
            },
        )
    options = _parse_options(call, definition)
    if not runtime.presence.is_on:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="machine_off"
        )
    if runtime.brewer.is_brewing:
        raise HomeAssistantError(
            translation_domain=DOMAIN, translation_key="already_brewing"
        )

    accepted: asyncio.Future[None] = hass.loop.create_future()

    async def _brew_and_follow() -> None:
        result = await runtime.brewer.async_brew(
            product, options, accepted, runtime.status.async_set_updated_data
        )
        if result is BrewResult.NOT_SENT:
            return
        if result is BrewResult.LOST:
            runtime.status.async_refresh_soon()
        runtime.statistics.async_refresh_soon()

    # Belongs to the config entry, so that unloading it ends the connection
    entry.async_create_background_task(hass, _brew_and_follow(), f"{entry.title} brew")
    try:
        await accepted
    except HomeAssistantError as err:
        if isinstance(err.__cause__, InvalidPinError):
            entry.async_start_reauth_if_available(hass)
        raise

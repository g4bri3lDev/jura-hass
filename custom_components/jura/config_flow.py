"""Config flow for JURA."""

import asyncio
from collections.abc import Mapping
import logging
from typing import Any, override

from bleak.exc import BleakError
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_ble_device_from_address,
    async_discovered_service_info,
    async_last_service_info,
    async_request_active_scan,
)
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS, CONF_PIN
import probatio
from py_jura import (
    ARTICLE_NAMES,
    AdvertisementInfo,
    InvalidPinError,
    JuraError,
    JuraMachine,
    parse_manufacturer_data,
)
from py_jura.protocol import DEFAULT_KEY, build_pin_command

from .const import CONF_ARTICLE_NUMBER, DOMAIN, NAME_PREFIX

_LOGGER = logging.getLogger(__name__)

# A machine that stops responding would otherwise hold the dialog and a connection slot.
CONNECT_TIMEOUT = 45

PIN_SCHEMA = probatio.Schema({probatio.Required(probatio.Secret(CONF_PIN)): str})


def _parse(info: BluetoothServiceInfoBleak | None) -> AdvertisementInfo | None:
    return parse_manufacturer_data(info.manufacturer_data) if info is not None else None


class JuraConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for JURA."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._address = ""
        self._article_number = 0
        self._discovered: dict[str, str] = {}

    async def _async_identify(self) -> AdvertisementInfo | None:
        """Return the model data, which only an active scan receives."""

        def _last() -> AdvertisementInfo | None:
            return _parse(
                async_last_service_info(self.hass, self._address, connectable=True)
            )

        if (advertisement := _last()) is None:
            await async_request_active_scan(self.hass)
            advertisement = _last()
        return advertisement

    async def _async_try_connect(
        self, address: str, article_number: int, pin: str | None, errors: dict[str, str]
    ) -> bool:
        """Connect once; fill in errors and return False on failure."""
        ble_device = async_ble_device_from_address(self.hass, address, connectable=True)
        if ble_device is None:
            errors["base"] = "cannot_connect"
            return False
        info = async_last_service_info(self.hass, address, connectable=True)
        try:
            async with (
                asyncio.timeout(CONNECT_TIMEOUT),
                JuraMachine.from_ble_device(
                    ble_device,
                    info.advertisement if info is not None else None,
                    pin=pin,
                    article_number=article_number,
                ),
            ):
                return True
        except InvalidPinError:
            errors[CONF_PIN if pin is not None else "base"] = "invalid_auth"
        except JuraError, BleakError, TimeoutError:
            errors["base"] = "cannot_connect"
        except Exception:
            _LOGGER.exception("Unexpected error while connecting to %s", address)
            errors["base"] = "unknown"
        return False

    async def _async_try_pin(
        self, address: str, article_number: int, pin: str, errors: dict[str, str]
    ) -> bool:
        try:
            build_pin_command(DEFAULT_KEY, pin)
        except ValueError:
            errors[CONF_PIN] = "invalid_pin"
            return False
        return await self._async_try_connect(address, article_number, pin, errors)

    def _create_entry(self, pin: str | None = None) -> ConfigFlowResult:
        data: dict[str, Any] = {
            CONF_ADDRESS: self._address,
            CONF_ARTICLE_NUMBER: self._article_number,
        }
        if pin is not None:
            data[CONF_PIN] = pin
        return self.async_create_entry(
            title=ARTICLE_NAMES[self._article_number], data=data
        )

    async def _async_set_up_selected(
        self, errors: dict[str, str]
    ) -> ConfigFlowResult | None:
        """Identify and test the selected machine; return None if errors were set."""
        advertisement = await self._async_identify()
        if advertisement is None:
            errors["base"] = "cannot_identify"
            return None
        if advertisement.article_number not in ARTICLE_NAMES:
            return self.async_abort(reason="not_supported")
        self._article_number = advertisement.article_number
        if advertisement.pin_required:
            return await self.async_step_pin()
        if await self._async_try_connect(
            self._address, self._article_number, None, errors
        ):
            return self._create_entry()
        return None

    @override
    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a machine found by the bluetooth integration."""
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        name = discovery_info.name
        if (advertisement := _parse(discovery_info)) is not None:
            if advertisement.article_number not in ARTICLE_NAMES:
                return self.async_abort(reason="not_supported")
            name = f"JURA {ARTICLE_NAMES[advertisement.article_number]}"
        self._address = discovery_info.address
        self.context["title_placeholders"] = {"name": name}
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Contact the machine once the user confirms."""
        errors: dict[str, str] = {}
        if (
            user_input is not None
            and (result := await self._async_set_up_selected(errors)) is not None
        ):
            return result
        self._set_confirm_only()
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders=self.context["title_placeholders"],
            errors=errors,
        )

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick one of the machines currently in range."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._address = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(self._address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            if (result := await self._async_set_up_selected(errors)) is not None:
                return result

        configured = self._async_current_ids(include_ignore=False)
        for info in async_discovered_service_info(self.hass, connectable=True):
            if info.address in configured or not info.name.startswith(NAME_PREFIX):
                continue
            advertisement = _parse(info)
            article = advertisement.article_number if advertisement else 0
            name = ARTICLE_NAMES.get(article, info.name)
            self._discovered[info.address] = f"{name} ({info.address})"
        if not self._discovered:
            return self.async_abort(reason="no_devices_found")
        return self.async_show_form(
            step_id="user",
            data_schema=probatio.Schema(
                {probatio.Required(CONF_ADDRESS): probatio.In(self._discovered)}
            ),
            errors=errors,
        )

    async def async_step_pin(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the PIN set on the machine."""
        errors: dict[str, str] = {}
        if user_input is not None:
            pin = user_input[CONF_PIN]
            if await self._async_try_pin(
                self._address, self._article_number, pin, errors
            ):
                return self._create_entry(pin)
        return self.async_show_form(
            step_id="pin", data_schema=PIN_SCHEMA, errors=errors
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle a missing or rejected PIN."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the new PIN."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            pin = user_input[CONF_PIN]
            if await self._async_try_pin(
                entry.data[CONF_ADDRESS], entry.data[CONF_ARTICLE_NUMBER], pin, errors
            ):
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PIN: pin}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=PIN_SCHEMA,
            description_placeholders={"name": entry.title},
            errors=errors,
        )

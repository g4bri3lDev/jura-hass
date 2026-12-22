"""Button for JURA."""

from typing import override

from bleak.exc import BleakError
from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from py_jura import JuraError

from .const import COMMAND_TIMEOUT, DOMAIN
from .coordinator import JuraConfigEntry
from .entity import JuraEntity

PARALLEL_UPDATES = 1

SWITCH_OFF = ButtonEntityDescription(key="switch_off", translation_key="switch_off")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JuraConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the button."""
    async_add_entities([JuraSwitchOffButton(entry, SWITCH_OFF)])


class JuraSwitchOffButton(JuraEntity, ButtonEntity):
    """Switches the machine off. Bluetooth offers no way to switch it on."""

    _attr_should_poll = False

    def __init__(
        self, entry: JuraConfigEntry, description: ButtonEntityDescription
    ) -> None:
        """Initialize the button."""
        super().__init__(entry, description)
        self._connection = entry.runtime_data.connection

    @override
    async def async_added_to_hass(self) -> None:
        """Follow the machine being switched on and off."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._presence.async_add_listener(self.async_write_ha_state)
        )

    @property
    @override
    def available(self) -> bool:
        """Return whether there is anything to switch off."""
        return self._presence.is_on

    @override
    async def async_press(self) -> None:
        """Switch the machine off."""
        try:
            async with self._connection.session(COMMAND_TIMEOUT) as machine:
                initialized = (await machine.get_status()).initialized
                if initialized:
                    await machine.shutdown()
        except (JuraError, BleakError, TimeoutError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"error": str(err) or type(err).__name__},
            ) from err
        if not initialized:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="machine_starting"
            )

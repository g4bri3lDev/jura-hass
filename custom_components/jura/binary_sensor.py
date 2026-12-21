"""Binary sensor for JURA."""

from typing import override

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import JuraConfigEntry
from .entity import JuraEntity

PARALLEL_UPDATES = 0

POWER = BinarySensorEntityDescription(
    key="power", device_class=BinarySensorDeviceClass.POWER
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JuraConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensor."""
    async_add_entities([JuraPowerSensor(entry, POWER)])


class JuraPowerSensor(JuraEntity, BinarySensorEntity):
    """Whether the machine is switched on."""

    _attr_should_poll = False

    @override
    async def async_added_to_hass(self) -> None:
        """Follow the machine being switched on and off."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self._presence.async_add_listener(self.async_write_ha_state)
        )

    @property
    @override
    def is_on(self) -> bool:
        """Return whether the machine is on."""
        return self._presence.is_on

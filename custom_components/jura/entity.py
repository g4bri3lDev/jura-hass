"""Base entity for JURA."""

from homeassistant.const import CONF_ADDRESS
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.entity import Entity, EntityDescription
from py_jura import ARTICLE_NAMES

from .const import CONF_ARTICLE_NUMBER
from .coordinator import JuraConfigEntry


class JuraEntity(Entity):
    """An entity belonging to one machine."""

    _attr_has_entity_name = True

    def __init__(self, entry: JuraConfigEntry, description: EntityDescription) -> None:
        """Initialize the entity."""
        self.entity_description = description
        self._presence = entry.runtime_data.presence
        address: str = entry.data[CONF_ADDRESS]
        article_number: int = entry.data[CONF_ARTICLE_NUMBER]
        self._attr_unique_id = f"{address}_{description.key}"
        self._attr_device_info = DeviceInfo(
            connections={(CONNECTION_BLUETOOTH, address)},
            name=entry.title,
            manufacturer="JURA",
            model=ARTICLE_NAMES[article_number],
            model_id=str(article_number),
        )

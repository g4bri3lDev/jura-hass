"""The JURA integration."""

from homeassistant.core import HomeAssistant

from .coordinator import JuraConfigEntry


async def async_setup_entry(hass: HomeAssistant, entry: JuraConfigEntry) -> bool:
    """Set up a machine from a config entry."""
    return True

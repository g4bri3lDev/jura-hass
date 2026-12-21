"""The JURA integration."""

from homeassistant.const import CONF_ADDRESS, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .coordinator import JuraConfigEntry, JuraRuntimeData
from .services import async_setup_services

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.BUTTON, Platform.SENSOR]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions, which exist even while no machine is loaded."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: JuraConfigEntry) -> bool:
    """Set up a machine from a config entry.

    This succeeds while the machine is off, which is its normal state when Home
    Assistant starts. It is read as soon as it is switched on.
    """
    runtime = entry.runtime_data = JuraRuntimeData.create(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    @callback
    def _update_firmware_versions() -> None:
        data = runtime.statistics.data_or_none
        registry = dr.async_get(hass)
        device = registry.async_get_device_by_connection(
            (dr.CONNECTION_BLUETOOTH, entry.data[CONF_ADDRESS]), entry.entry_id
        )
        if data is None or device is None:
            return
        registry.async_update_device(
            device.id,
            sw_version=data.info.machine_version,
            hw_version=f"Smart Connect {data.info.bluefrog_version}",
        )

    entry.async_on_unload(
        runtime.statistics.async_add_listener(_update_firmware_versions)
    )
    entry.async_on_unload(runtime.async_start())
    return True


async def async_unload_entry(hass: HomeAssistant, entry: JuraConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

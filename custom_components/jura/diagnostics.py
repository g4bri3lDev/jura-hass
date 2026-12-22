"""Diagnostics for JURA."""

from dataclasses import asdict
from typing import Any

from homeassistant.components.bluetooth import async_last_service_info
from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_ADDRESS, CONF_PIN
from homeassistant.core import HomeAssistant
from py_jura import parse_manufacturer_data

from .coordinator import JuraConfigEntry, JuraStatistics

TO_REDACT = {
    CONF_ADDRESS,
    CONF_PIN,
    "unique_id",
    "discovery_keys",
    "serial_number",
    "machine_number",
}


def _statistics(data: JuraStatistics) -> dict[str, Any]:
    return {
        "counts": {
            "total_count": data.counts.total_count,
            "product_counts": {
                product.name.lower(): count
                for product, count in data.counts.product_counts.items()
            },
        },
        "maintenance": asdict(data.maintenance),
        "info": asdict(data.info),
    }


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: JuraConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    runtime = entry.runtime_data
    info = async_last_service_info(hass, entry.data[CONF_ADDRESS], connectable=True)
    advertisement = (
        parse_manufacturer_data(info.manufacturer_data) if info is not None else None
    )
    statistics = runtime.statistics.data_or_none
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "power": runtime.presence.is_on,
        "advertisement": async_redact_data(asdict(advertisement), TO_REDACT)
        if advertisement is not None
        else None,
        "status": runtime.status.data_or_none,
        "alerts": list(runtime.status.alerts),
        "progress_state": runtime.status.progress_state,
        "status_success": runtime.status.last_update_success,
        "statistics": _statistics(statistics) if statistics is not None else None,
        "statistics_success": runtime.statistics.last_update_success,
    }

"""Tests for diagnostics."""

import json

from homeassistant.setup import async_setup_component
from pytest_homeassistant.components.diagnostics import get_diagnostics_for_config_entry

from . import ADDRESS, make_entry, setup_entry


async def test_diagnostics(hass, hass_client, machine) -> None:
    assert await async_setup_component(hass, "diagnostics", {})
    entry = await setup_entry(hass, make_entry("4711"))
    result = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert result["power"] is True
    assert result["status"] == "ready"
    assert result["alerts"] == ["coffee_ready", "energy_safe", "active_rf_filter"]
    assert result["progress_state"] == 0
    assert result["statistics"]["counts"]["product_counts"]["cappuccino"] == 268
    assert result["statistics"]["info"]["machine_version"] == "EF533M V01.18"
    assert result["advertisement"]["bluefrog_version"] == "5.8"
    assert result["advertisement"]["serial_number"] == "**REDACTED**"
    assert result["advertisement"]["machine_number"] == "**REDACTED**"
    text = json.dumps(result)
    assert ADDRESS not in text
    assert "4711" not in text


async def test_diagnostics_while_off(hass, hass_client, machine) -> None:
    assert await async_setup_component(hass, "diagnostics", {})
    entry = await setup_entry(hass, on=False)
    result = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert result["power"] is False
    assert result["status"] is None
    assert result["statistics"] is None
    assert result["advertisement"] is None

"""Tests for setup, unloading and the device."""

from bleak.exc import BleakError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.helpers import device_registry as dr

from . import ADDRESS, advance, inject_advert, setup_entry, state


async def test_setup_while_machine_is_off(hass, machine) -> None:
    entry = await setup_entry(hass, on=False)
    assert entry.state is ConfigEntryState.LOADED
    assert state(hass, "binary_sensor", "power") == STATE_OFF
    assert state(hass, "sensor", "status") == STATE_UNAVAILABLE
    assert machine.opened_with == []


async def test_setup_while_machine_is_on(hass, machine) -> None:
    inject_advert(hass)
    await setup_entry(hass, on=False)
    assert state(hass, "binary_sensor", "power") == STATE_ON
    assert state(hass, "sensor", "status") == "ready"


async def test_unload_stops_polling(hass, freezer, machine) -> None:
    entry = await setup_entry(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED
    attempts = len(machine.opened_with)
    await advance(hass, freezer, 1800, on=True)
    assert len(machine.opened_with) == attempts


async def test_device(hass, machine) -> None:
    entry = await setup_entry(hass)
    device = dr.async_get(hass).async_get_device_by_connection(
        (dr.CONNECTION_BLUETOOTH, ADDRESS), entry.entry_id
    )
    assert device is not None
    assert device.manufacturer == "JURA"
    assert device.model == "E8"
    assert device.model_id == "15084"
    assert device.sw_version == "EF533M V01.18"
    assert device.hw_version == "Smart Connect V05.08F"


async def test_firmware_is_kept_while_machine_is_off(hass, freezer, machine) -> None:
    entry = await setup_entry(hass)
    machine.error = BleakError("off")
    await advance(hass, freezer, 180)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    device = dr.async_get(hass).async_get_device_by_connection(
        (dr.CONNECTION_BLUETOOTH, ADDRESS), entry.entry_id
    )
    assert device is not None
    assert device.sw_version == "EF533M V01.18"

"""Tests for the binary sensor, sensors and button."""

from bleak.exc import BleakError
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from py_jura import MachineDisconnectedError, MachineStats
import pytest
from pytest_homeassistant.common import mock_restore_cache_with_extra_data

from custom_components.jura.const import DOMAIN

from . import ADDRESS, advance, entity_id, inject_advert, make_entry, setup_entry, state


async def switch_off(hass, freezer, machine) -> None:
    machine.error = BleakError("off")
    await advance(hass, freezer, 180)
    assert state(hass, "binary_sensor", "power") == STATE_OFF


def restore(hass: HomeAssistant, values: dict[str, tuple[str, int]]) -> None:
    mock_restore_cache_with_extra_data(
        hass,
        [
            (
                State(entity, str(value)),
                {"native_value": value, "native_unit_of_measurement": unit},
            )
            for entity, (unit, value) in values.items()
        ],
    )


async def test_default_entities(hass, machine) -> None:
    entry = await setup_entry(hass)
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    prefix = f"{ADDRESS}_"
    enabled = {e.unique_id.removeprefix(prefix) for e in entities if not e.disabled}
    assert enabled == {
        "power",
        "status",
        "total_drinks",
        "cleaning_remaining",
        "filter_remaining",
        "switch_off",
    }
    disabled = {e.unique_id.removeprefix(prefix) for e in entities if e.disabled}
    assert len(disabled) == 11  # one per drink of the E8
    assert "count_cappuccino" in disabled


async def test_values(hass, machine) -> None:
    await setup_entry(hass)
    assert state(hass, "sensor", "total_drinks") == "8737"
    assert state(hass, "sensor", "cleaning_remaining") == "20"
    assert state(hass, "sensor", "filter_remaining") == "30"
    total = hass.states.get(entity_id(hass, "sensor", "total_drinks"))
    assert total.attributes["state_class"] == "total_increasing"
    assert total.name == "E8 Total drinks"


async def test_count_per_drink(hass, machine) -> None:
    registry = er.async_get(hass)
    entry = make_entry()
    entry.add_to_hass(hass)
    registry.async_get_or_create(
        "sensor", DOMAIN, f"{ADDRESS}_count_cappuccino", config_entry=entry
    )
    await setup_entry(hass, entry)
    assert state(hass, "sensor", "count_cappuccino") == "268"


async def test_status_follows_alerts_and_switching_off(hass, freezer, machine) -> None:
    await setup_entry(hass)
    machine.alert_bits = {1, 13}
    await advance(hass, freezer, 90, on=True)
    assert state(hass, "sensor", "status") == "fill_water"
    await switch_off(hass, freezer, machine)
    assert state(hass, "sensor", "status") == STATE_UNAVAILABLE
    # Switched on again: the old status must not reappear before it is read
    inject_advert(hass)
    await hass.async_block_till_done()
    assert state(hass, "binary_sensor", "power") == STATE_ON
    assert state(hass, "sensor", "status") == STATE_UNAVAILABLE


async def test_status_unknown_until_the_machine_is_initialized(
    hass, freezer, machine
) -> None:
    """Right after connecting, the machine reports no real alerts for some seconds."""
    machine.initialized = False
    machine.alert_bits = set()
    await setup_entry(hass)
    assert state(hass, "sensor", "status") == STATE_UNAVAILABLE
    machine.initialized = True
    machine.alert_bits = {1}
    await advance(hass, freezer, 70, on=True)
    assert state(hass, "sensor", "status") == "fill_water"


async def test_counts_survive_switching_off(hass, freezer, machine) -> None:
    await setup_entry(hass)
    await switch_off(hass, freezer, machine)
    assert state(hass, "sensor", "total_drinks") == "8737"
    assert state(hass, "sensor", "cleaning_remaining") == "20"


async def test_counts_survive_failed_reads(hass, freezer, machine) -> None:
    await setup_entry(hass)
    machine.read_error = MachineDisconnectedError("lost")
    await advance(hass, freezer, 20 * 60, on=True)
    assert state(hass, "sensor", "total_drinks") == "8737"
    assert state(hass, "sensor", "status") == STATE_UNAVAILABLE


async def test_counts_are_restored_and_then_replaced(hass, machine) -> None:
    restore(hass, {"sensor.e8_total_drinks": ("drinks", 8700)})
    await setup_entry(hass, on=False)
    assert state(hass, "sensor", "total_drinks") == "8700"
    inject_advert(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert state(hass, "sensor", "total_drinks") == "8737"


async def test_nothing_to_restore(hass, machine) -> None:
    await setup_entry(hass, on=False)
    assert state(hass, "sensor", "total_drinks") == STATE_UNAVAILABLE


async def test_descaling_appears_when_reported(hass, freezer, machine) -> None:
    await setup_entry(hass)
    registry = er.async_get(hass)
    unique_id = f"{ADDRESS}_descaling_remaining"
    assert registry.async_get_entity_id("sensor", DOMAIN, unique_id) is None
    machine.percentages["decalc"] = 55
    await advance(hass, freezer, 16 * 60, on=True)
    assert state(hass, "sensor", "descaling_remaining") == "55"
    del machine.percentages["decalc"]
    await advance(hass, freezer, 16 * 60, on=True)
    assert state(hass, "sensor", "descaling_remaining") == STATE_UNAVAILABLE


async def test_descaling_restored_while_off(hass, machine) -> None:
    entry = make_entry()
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "sensor",
        DOMAIN,
        f"{ADDRESS}_descaling_remaining",
        config_entry=entry,
        suggested_object_id="e8_descaling_remaining",
    )
    restore(hass, {"sensor.e8_descaling_remaining": ("%", 55)})
    await setup_entry(hass, entry, on=False)
    assert state(hass, "sensor", "descaling_remaining") == "55"


async def test_new_count_never_drops(hass, freezer, machine) -> None:
    await setup_entry(hass)
    machine.stats = MachineStats(total_count=8738, product_counts={})
    await advance(hass, freezer, 16 * 60, on=True)
    assert state(hass, "sensor", "total_drinks") == "8738"


async def press_switch_off(hass: HomeAssistant) -> None:
    await hass.services.async_call(
        "button",
        "press",
        {"entity_id": entity_id(hass, "button", "switch_off")},
        blocking=True,
    )


async def test_switch_off_button(hass, freezer, machine) -> None:
    await setup_entry(hass)
    assert state(hass, "button", "switch_off") == STATE_UNKNOWN
    machine.calls.clear()
    await press_switch_off(hass)
    # The machine takes commands only once it is initialized, which the status waits for
    assert machine.calls == ["get_status", "shutdown"]
    machine.initialized = False
    machine.calls.clear()
    with pytest.raises(HomeAssistantError, match="still starting"):
        await press_switch_off(hass)
    assert "shutdown" not in machine.calls
    machine.initialized = True
    machine.error = BleakError("busy")
    with pytest.raises(HomeAssistantError, match="busy"):
        await press_switch_off(hass)
    await switch_off(hass, freezer, machine)
    assert state(hass, "button", "switch_off") == STATE_UNAVAILABLE

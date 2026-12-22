"""Tests for the brew action."""

import asyncio
from collections.abc import Generator
from unittest.mock import patch

from bleak.exc import BleakError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from py_jura import (
    BrewProgress,
    InvalidPinError,
    MachineBlockedError,
    MachineDisconnectedError,
    MachineStats,
    Product,
    Temperature,
)
import pytest

from custom_components.jura.const import DOMAIN

from . import ADDRESS, entity_id, setup_entry, state
from .fake_machine import DEFINITION

IDLE = BrewProgress(0x00, 0)
STARTING = BrewProgress(0x39, 4)
BREWING = BrewProgress(0x3C, 4)
DONE = BrewProgress(0x3E, 4)

DEFAULTS = {
    "strength": None,
    "water_ml": None,
    "milk_ml": None,
    "milk_break_ml": None,
    "temperature": None,
}


@pytest.fixture(autouse=True)
def fast() -> Generator[None]:
    """Shorten the waiting times."""
    with (
        patch("custom_components.jura.brewing.PROGRESS_INTERVAL", 0),
        patch("custom_components.jura.brewing.START_TIMEOUT", 0.05),
        patch("custom_components.jura.brewing.BREW_TIMEOUT", 0.3),
    ):
        yield


async def brew(hass: HomeAssistant, **data) -> None:
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    device = dr.async_get(hass).async_get_device_by_connection(
        (dr.CONNECTION_BLUETOOTH, ADDRESS), entry.entry_id
    )
    await hass.services.async_call(
        DOMAIN,
        "brew",
        {"device_id": device.id, "product": "cappuccino", **data},
        blocking=True,
    )


async def finish(hass: HomeAssistant) -> None:
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_defaults(hass, machine) -> None:
    await setup_entry(hass)
    machine.progress = [DONE]
    await brew(hass)
    await finish(hass)
    assert machine.brews == [(Product.CAPPUCCINO, DEFAULTS)]


async def test_all_options(hass, machine) -> None:
    await setup_entry(hass)
    machine.progress = [DONE]
    await brew(
        hass,
        product="latte_macchiato",
        strength=6,
        water=60,
        milk=14,
        milk_break=20,
        temperature="high",
    )
    await finish(hass)
    assert machine.brews == [
        (
            Product.LATTE_MACCHIATO,
            {
                "strength": 6,
                "water_ml": 60,
                "milk_ml": 14,
                "milk_break_ml": 20,
                "temperature": Temperature.HIGH,
            },
        )
    ]


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"product": "mocaccino"}, "mocaccino"),
        ({"strength": 9}, "strength"),
        ({"water": 20}, "water"),
        ({"water": 245}, "water"),
        ({"milk": 121}, "milk"),
        ({"milk_break": 5}, "milk break"),  # a cappuccino has none
        ({"product": "milk_portion", "strength": 3}, "strength"),
        ({"temperature": "low"}, "temperature"),
        ({"product": "milk_portion", "temperature": "high"}, "temperature"),
    ],
)
async def test_unsupported_values(hass, machine, data, message) -> None:
    await setup_entry(hass)
    attempts = len(machine.opened_with)
    with pytest.raises(ServiceValidationError, match=message):
        await brew(hass, **data)
    assert len(machine.opened_with) == attempts


async def test_machine_off(hass, machine) -> None:
    await setup_entry(hass, on=False)
    with pytest.raises(HomeAssistantError, match="off"):
        await brew(hass)
    assert machine.opened_with == []


async def test_machine_not_initialized(hass, machine) -> None:
    await setup_entry(hass)
    machine.initialized = False
    with pytest.raises(HomeAssistantError, match="still starting"):
        await brew(hass)
    assert machine.brews == []


async def test_machine_blocked(hass, machine) -> None:
    await setup_entry(hass)
    machine.brew_error = MachineBlockedError([DEFINITION.alerts[1]])
    with pytest.raises(HomeAssistantError, match="fill water"):
        await brew(hass)
    await finish(hass)
    assert machine.open_sessions == 0


@pytest.mark.parametrize(
    "error", [BleakError("no slot"), MachineDisconnectedError("no slot")]
)
async def test_cannot_connect(hass, machine, error) -> None:
    await setup_entry(hass)
    machine.error = error
    with pytest.raises(HomeAssistantError, match="no slot"):
        await brew(hass)


async def test_rejected_pin(hass, machine) -> None:
    entry = await setup_entry(hass)
    machine.error = InvalidPinError("rejected")
    with (
        patch.object(entry, "async_start_reauth_if_available") as start_reauth,
        pytest.raises(HomeAssistantError, match="PIN"),
    ):
        await brew(hass)
    start_reauth.assert_called_once()


async def test_status_follows_the_drink(hass, machine) -> None:
    await setup_entry(hass)
    seen: list[str] = []
    status = entity_id(hass, "sensor", "status")

    @callback
    def record(event: Event) -> None:
        if event.data["entity_id"] == status:
            seen.append(event.data["new_state"].state)

    hass.bus.async_listen("state_changed", record)
    machine.progress = [IDLE, STARTING, STARTING, BREWING, BREWING, DONE]
    machine.stats = MachineStats(total_count=8738, product_counts={})
    await brew(hass)
    assert machine.open_sessions == 1  # accepted, but not done yet
    assert state(hass, "sensor", "total_drinks") == "8737"
    await finish(hass)
    assert seen == ["starting", "brewing", "done"]
    assert machine.open_sessions == 0
    assert state(hass, "sensor", "total_drinks") == "8738"


async def test_ends_when_idle_again_without_done(hass, machine) -> None:
    await setup_entry(hass)
    machine.progress = [STARTING, BREWING, IDLE, BREWING]
    await brew(hass)
    await finish(hass)
    assert machine.progress == [BREWING]  # not read any more
    assert state(hass, "sensor", "status") == "ready"


async def test_ends_if_the_drink_never_starts(hass, machine) -> None:
    await setup_entry(hass)
    await brew(hass)
    await finish(hass)
    assert machine.open_sessions == 0


async def test_ends_if_progress_is_stuck(hass, machine) -> None:
    await setup_entry(hass)
    machine.progress = [BREWING] * 1_000_000
    await brew(hass)
    await finish(hass)
    assert machine.open_sessions == 0
    machine.progress = []


async def test_connection_lost_during_the_drink(hass, machine, caplog) -> None:
    await setup_entry(hass)
    machine.progress = [STARTING, MachineDisconnectedError("lost")]
    await brew(hass)
    await finish(hass)
    assert machine.open_sessions == 0
    assert state(hass, "sensor", "status") == "ready"  # read again right away
    assert "Traceback" not in caplog.text.split("dbus_fast")[-1]
    machine.progress = [DONE]
    await brew(hass)
    await finish(hass)
    assert len(machine.brews) == 2


async def test_second_drink_while_brewing(hass, machine) -> None:
    await setup_entry(hass)
    machine.progress = [BREWING] * 20 + [DONE]
    await brew(hass)
    with pytest.raises(HomeAssistantError, match="already"):
        await brew(hass)
    await finish(hass)
    assert len(machine.brews) == 1


async def test_waits_for_a_running_statistics_read(hass, machine) -> None:
    entry = await setup_entry(hass)
    machine.stats_gate = asyncio.Event()
    refresh = hass.async_create_task(entry.runtime_data.statistics.async_refresh())
    for _ in range(20):
        await asyncio.sleep(0)
    assert machine.open_sessions == 1
    machine.progress = [DONE]
    order = hass.async_create_task(brew(hass))
    for _ in range(20):
        await asyncio.sleep(0)
    assert machine.brews == []
    machine.stats_gate.set()
    await refresh
    await order
    await finish(hass)
    assert len(machine.brews) == 1
    assert machine.max_open_sessions == 1


async def order_behind_statistics_read(hass, machine, entry) -> asyncio.Task[None]:
    machine.stats_gate = asyncio.Event()
    entry.runtime_data.statistics.async_refresh_soon()
    for _ in range(20):
        await asyncio.sleep(0)
    order = hass.async_create_task(brew(hass))
    for _ in range(20):
        await asyncio.sleep(0)
    return order


async def test_withdrawn_order_is_not_made(hass, machine) -> None:
    """A script that is stopped while waiting must not pour coffee later."""
    entry = await setup_entry(hass)
    order = await order_behind_statistics_read(hass, machine, entry)
    order.cancel()
    await asyncio.sleep(0)
    machine.stats_gate.set()
    await finish(hass)
    assert machine.brews == []
    assert entry.runtime_data.brewer.is_brewing is False


async def test_order_withdrawn_while_it_is_sent_is_still_followed(
    hass, machine
) -> None:
    await setup_entry(hass)
    machine.progress = [BREWING, DONE]
    machine.brew_gate = asyncio.Event()
    order = hass.async_create_task(brew(hass))
    while not machine.brew_waiting:  # noqa: ASYNC110
        await asyncio.sleep(0)
    order.cancel()
    await asyncio.sleep(0)
    machine.stats = MachineStats(total_count=8738, product_counts={})
    machine.brew_gate.set()
    await finish(hass)
    assert machine.progress == []
    assert state(hass, "sensor", "total_drinks") == "8738"


@pytest.mark.parametrize("progress", [STARTING, BREWING])
async def test_drink_started_at_the_machine(hass, machine, progress) -> None:
    await setup_entry(hass)
    machine.progress_before = progress
    with pytest.raises(HomeAssistantError, match="already"):
        await brew(hass)
    assert machine.brews == []


async def test_previous_drink_still_shown_as_done(hass, machine) -> None:
    await setup_entry(hass)
    machine.progress_before = DONE
    machine.progress = [DONE, DONE, STARTING, BREWING, DONE, BREWING]
    await brew(hass)
    await finish(hass)
    assert machine.progress == [BREWING]  # followed to the second done, no further


@pytest.mark.parametrize("error", [BleakError("dropped"), TimeoutError()])
async def test_unknown_whether_the_order_arrived(hass, machine, error) -> None:
    await setup_entry(hass)
    reads = machine.calls.count("get_stats")
    machine.brew_error = error
    with pytest.raises(HomeAssistantError, match="may have been started"):
        await brew(hass)
    await finish(hass)
    assert machine.calls.count("get_stats") == reads + 1
    assert machine.open_sessions == 0


async def test_unload_during_a_drink(hass, machine) -> None:
    entry = await setup_entry(hass)
    machine.progress = [BREWING] * 1_000_000
    await brew(hass)
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert machine.open_sessions == 0
    machine.progress = []


async def test_unload_while_the_order_waits(hass, machine) -> None:
    entry = await setup_entry(hass)
    machine.stats_gate = asyncio.Event()
    entry.runtime_data.statistics.async_refresh_soon()
    for _ in range(20):
        await asyncio.sleep(0)
    order = hass.async_create_task(brew(hass))
    for _ in range(20):
        await asyncio.sleep(0)
    assert await hass.config_entries.async_unload(entry.entry_id)
    with pytest.raises(HomeAssistantError, match="cancelled"):
        await order
    assert machine.brews == []


async def test_action_exists_without_a_machine(hass) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
    assert hass.services.has_service(DOMAIN, "brew")

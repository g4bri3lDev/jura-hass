"""Tests for the connection and the coordinators."""

import asyncio
from collections.abc import AsyncGenerator
import logging
from unittest.mock import patch

from bleak.exc import BleakError
from homeassistant.core import HomeAssistant
from py_jura import InvalidPinError, MachineDisconnectedError
import pytest

from custom_components.jura.coordinator import JuraRuntimeData
from custom_components.jura.status import JuraStatus

from . import ARTICLE_NUMBER, advance, inject_advert, make_entry


@pytest.fixture
def pin() -> str | None:
    return None


@pytest.fixture
async def runtime(hass: HomeAssistant, machine, pin) -> AsyncGenerator[JuraRuntimeData]:
    entry = make_entry(pin)
    entry.add_to_hass(hass)
    runtime = JuraRuntimeData.create(hass, entry)
    # Coordinators only poll while something listens, as entities do.
    cancel = [
        runtime.status.async_add_listener(lambda: None),
        runtime.statistics.async_add_listener(lambda: None),
        runtime.async_start(),
    ]
    yield runtime
    for func in cancel:
        func()


async def switch_on(hass: HomeAssistant) -> None:
    inject_advert(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_no_connection_while_off(hass, freezer, machine, runtime) -> None:
    await advance(hass, freezer, 3600)
    assert machine.opened_with == []


async def test_reads_everything_at_switch_on(hass, machine, runtime) -> None:
    await switch_on(hass)
    assert runtime.status.data is JuraStatus.READY
    assert runtime.statistics.data.counts.total_count == 8737
    assert runtime.statistics.data.maintenance.percentages["cleaning"] == 20
    assert runtime.statistics.data.info.machine_version == "EF533M V01.18"
    # The status is quick to read, so it goes first
    assert machine.calls[0] == "get_status"


async def test_reads_at_once_if_already_on(hass, machine) -> None:
    inject_advert(hass)
    entry = make_entry()
    entry.add_to_hass(hass)
    runtime = JuraRuntimeData.create(hass, entry)
    stop = runtime.async_start()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert runtime.status.data is JuraStatus.READY
    stop()


async def test_intervals(hass, freezer, machine, runtime) -> None:
    await switch_on(hass)
    await advance(hass, freezer, 14 * 60, on=True)
    # Time moves in 30 s steps and Home Assistant adds jitter, so not exactly 15
    assert 9 <= machine.calls.count("get_status") <= 15
    assert machine.calls.count("get_stats") == 1
    await advance(hass, freezer, 2 * 60, on=True)
    assert machine.calls.count("get_stats") == 2


async def test_stops_when_switched_off_and_resumes(
    hass, freezer, machine, runtime
) -> None:
    await switch_on(hass)
    machine.error = BleakError("not reachable")
    await advance(hass, freezer, 180)
    assert runtime.presence.is_on is False
    attempts = len(machine.opened_with)
    await advance(hass, freezer, 3600)
    assert len(machine.opened_with) == attempts
    machine.error = None
    await switch_on(hass)
    assert machine.calls.count("get_stats") == 2


async def test_failed_connections_do_not_count_as_presence(
    hass, freezer, machine, runtime
) -> None:
    machine.error = BleakError("gone")
    await switch_on(hass)
    await advance(hass, freezer, 120)
    assert runtime.presence.is_on is False


async def test_sessions_never_overlap_and_always_close(hass, machine, runtime) -> None:
    await switch_on(hass)
    assert machine.sessions == 2
    assert machine.max_open_sessions == 1
    assert machine.open_sessions == 0


async def test_waiting_for_the_other_read_is_not_a_timeout(
    hass, freezer, machine, runtime
) -> None:
    gate = machine.stats_gate = asyncio.Event()
    inject_advert(hass)
    await hass.async_block_till_done()
    refresh = hass.async_create_task(runtime.status.async_refresh())
    await advance_without_waiting(hass, freezer, 40)
    gate.set()
    await refresh
    await hass.async_block_till_done(wait_background_tasks=True)
    assert runtime.status.last_update_success is True
    assert runtime.statistics.last_update_success is True


async def advance_without_waiting(hass, freezer, seconds: float) -> None:
    freezer.tick(seconds)
    inject_advert(hass)
    await asyncio.sleep(0)


@pytest.mark.parametrize(
    "error", [MachineDisconnectedError("lost"), BleakError("lost"), TimeoutError()]
)
@pytest.mark.parametrize("attribute", ["error", "read_error"])
async def test_errors_are_not_alarming_and_recover(
    hass, freezer, machine, runtime, caplog, error, attribute
) -> None:
    setattr(machine, attribute, error)
    await switch_on(hass)
    await advance(hass, freezer, 180, on=True)
    assert runtime.status.last_update_success is False
    assert runtime.statistics.last_update_success is False
    # Happens at every switch-off and when the app connects: one note per coordinator
    records = [
        r for r in caplog.records if r.levelno >= logging.INFO and "jura" in r.name
    ]
    assert [r.levelno for r in records] == [logging.INFO, logging.INFO]
    setattr(machine, attribute, None)
    await advance(hass, freezer, 90, on=True)
    assert runtime.status.data is JuraStatus.READY
    # A failed statistics read is retried soon, not after 15 minutes
    assert runtime.statistics.last_update_success is True


async def test_failure_at_switch_off_does_not_cause_an_extra_read(
    hass, freezer, machine, runtime
) -> None:
    await switch_on(hass)
    machine.error = BleakError("off")
    await advance(hass, freezer, 180)
    await runtime.statistics.async_refresh()  # was still waiting when it went off
    machine.error = None
    machine.calls.clear()
    await switch_on(hass)
    await advance(hass, freezer, 300, on=True)
    assert machine.calls.count("get_stats") == 1


async def test_rejected_pin_starts_reauth(hass, machine, runtime) -> None:
    machine.error = InvalidPinError("rejected")
    with patch.object(
        runtime.status.config_entry, "async_start_reauth_if_available"
    ) as start_reauth:
        await switch_on(hass)
    start_reauth.assert_called()


@pytest.mark.parametrize("pin", ["1234"])
async def test_connects_with_stored_data(hass, machine, runtime) -> None:
    await switch_on(hass)
    opened = machine.opened_with[0]
    assert opened["pin"] == "1234"
    assert opened["article_number"] == ARTICLE_NUMBER

"""Tests for the on/off detection."""

from datetime import timedelta
import logging
from unittest.mock import Mock

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant.common import async_fire_time_changed

from custom_components.jura.presence import JuraPresence

from . import ADDRESS, inject_advert


async def advance(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float
) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


@pytest.fixture
def listener() -> Mock:
    return Mock()


@pytest.fixture
async def presence(hass: HomeAssistant, listener: Mock):
    presence = JuraPresence(hass, ADDRESS)
    stop = presence.async_start()
    presence.async_add_listener(listener)
    yield presence
    stop()


async def test_on_at_first_advert(hass: HomeAssistant, presence, listener) -> None:
    assert presence.is_on is False
    inject_advert(hass)
    assert presence.is_on is True
    listener.assert_called_once_with()


async def test_identical_adverts_keep_it_on(hass, freezer, presence, listener) -> None:
    for _ in range(6):
        inject_advert(hass)
        await advance(hass, freezer, 60)
    assert presence.is_on is True
    listener.assert_called_once_with()


async def test_off_after_90_seconds(hass, freezer, presence, listener) -> None:
    inject_advert(hass)
    await advance(hass, freezer, 89)
    assert presence.is_on is True
    await advance(hass, freezer, 2)
    assert presence.is_on is False
    assert listener.call_count == 2


async def test_connection_counts_as_presence(hass, freezer, presence, listener) -> None:
    inject_advert(hass)
    with presence.connected():
        await advance(hass, freezer, 300)
        assert presence.is_on is True
    await advance(hass, freezer, 89)
    assert presence.is_on is True
    await advance(hass, freezer, 2)
    assert presence.is_on is False
    assert listener.call_count == 2


@pytest.mark.parametrize(("age", "expected"), [(10, True), (100, False)])
async def test_seen_before_start(hass, freezer, age: float, expected: bool) -> None:
    inject_advert(hass, age=age)
    presence = JuraPresence(hass, ADDRESS)
    stop = presence.async_start()
    assert presence.is_on is expected
    if expected:
        await advance(hass, freezer, 81)  # the advert is now older than 90 seconds
        assert presence.is_on is False
    stop()


async def test_other_devices_are_ignored(hass, presence) -> None:
    inject_advert(hass, address="AA:BB:CC:DD:EE:00")
    assert presence.is_on is False


async def test_silence_is_not_logged_as_a_problem(
    hass, freezer, presence, caplog
) -> None:
    inject_advert(hass)
    await advance(hass, freezer, 3600)
    assert presence.is_on is False
    assert not [
        r for r in caplog.records if r.levelno > logging.INFO and "jura" in r.name
    ]


async def test_removed_listener_and_stop(hass, freezer, listener) -> None:
    presence = JuraPresence(hass, ADDRESS)
    stop = presence.async_start()
    presence.async_add_listener(listener)()
    inject_advert(hass)
    listener.assert_not_called()
    stop()
    await advance(hass, freezer, 100)
    assert presence.is_on is True  # no timer left to change it

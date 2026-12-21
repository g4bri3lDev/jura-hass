"""Tests for the JURA integration."""

from datetime import timedelta

from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from bluetooth_data_tools import monotonic_time_coarse
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.const import CONF_ADDRESS, CONF_PIN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant.components.bluetooth import (
    inject_bluetooth_service_info_bleak,
)

from custom_components.jura.const import CONF_ARTICLE_NUMBER, DOMAIN

ADDRESS = "AA:BB:CC:DD:EE:FF"
NAME = "TT214H BlueFrog"
ARTICLE_NUMBER = 15084
MANUFACTURER_ID = 0x00AB
PIN_MANUFACTURER_ID = 0x00AC

# Scan response recorded from an E8
E8_DATA = bytes.fromhex("2a050803ec3a7cbd07009738703801000000000000000000000000")


def service_info(
    manufacturer_data: dict[int, bytes] | None = None,
    *,
    name: str = NAME,
    address: str = ADDRESS,
    age: float = 0,
) -> BluetoothServiceInfoBleak:
    """Build a service info as Home Assistant's bluetooth integration delivers it."""
    if manufacturer_data is None:
        manufacturer_data = {MANUFACTURER_ID: E8_DATA}
    advertisement = AdvertisementData(
        local_name=name,
        manufacturer_data=manufacturer_data,
        service_data={},
        service_uuids=[],
        tx_power=-127,
        rssi=-60,
        platform_data=(),
    )
    return BluetoothServiceInfoBleak(
        name=name,
        address=address,
        rssi=-60,
        manufacturer_data=manufacturer_data,
        service_data={},
        service_uuids=[],
        source="local",
        device=BLEDevice(address, name, {}),
        advertisement=advertisement,
        connectable=True,
        time=monotonic_time_coarse() - age,
        tx_power=-127,
    )


def inject_advert(
    hass: HomeAssistant,
    manufacturer_data: dict[int, bytes] | None = None,
    *,
    name: str = NAME,
    address: str = ADDRESS,
    age: float = 0,
) -> None:
    """Let Home Assistant receive one advert."""
    inject_bluetooth_service_info_bleak(
        hass, service_info(manufacturer_data, name=name, address=address, age=age)
    )


def make_entry(pin: str | None = None) -> MockConfigEntry:
    """Return a config entry for the test machine."""
    data = {CONF_ADDRESS: ADDRESS, CONF_ARTICLE_NUMBER: ARTICLE_NUMBER}
    if pin is not None:
        data[CONF_PIN] = pin
    return MockConfigEntry(domain=DOMAIN, unique_id=ADDRESS, title="E8", data=data)


async def advance(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    seconds: float,
    *,
    on: bool = False,
) -> None:
    """Move time forward in steps of at most 30 seconds; keep advertising if on."""
    while seconds > 0:
        step = min(seconds, 30)
        seconds -= step
        freezer.tick(timedelta(seconds=step))
        if on:
            inject_advert(hass)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)


async def setup_entry(
    hass: HomeAssistant, entry: MockConfigEntry | None = None, *, on: bool = True
) -> MockConfigEntry:
    """Set up the integration with the machine switched on or off."""
    entry = entry or make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    if on:
        # After the setup: with a frozen clock, Home Assistant forgets earlier adverts
        inject_advert(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


def entity_id(hass: HomeAssistant, platform: str, key: str) -> str:
    """Return the ID of the entity with the given unique ID suffix."""
    found = er.async_get(hass).async_get_entity_id(platform, DOMAIN, f"{ADDRESS}_{key}")
    assert found is not None, key
    return found


def state(hass: HomeAssistant, platform: str, key: str) -> str:
    """Return the state of the entity with the given unique ID suffix."""
    entity_state = hass.states.get(entity_id(hass, platform, key))
    assert entity_state is not None, key
    return entity_state.state

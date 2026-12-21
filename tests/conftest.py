"""Fixtures for the JURA tests."""

from collections.abc import AsyncGenerator, Generator
from unittest.mock import patch

from habluetooth import get_manager
from homeassistant.core import HomeAssistant
import pytest

from .fake_machine import FakeMachine


@pytest.fixture
def freeze_first(request: pytest.FixtureRequest) -> None:
    """Freeze the clock before Home Assistant starts, in tests that use a frozen clock.

    Otherwise the clock jumps while its bluetooth timers run, and they fire at random.
    """
    if "freezer" in request.fixturenames:
        request.getfixturevalue("freezer")


@pytest.fixture
async def stop_bluetooth_manager(
    freeze_first: None, hass: HomeAssistant
) -> AsyncGenerator[None]:
    """Stop Home Assistant's bluetooth manager after its config entry is unloaded.

    Otherwise its timer trips the check for leftover timers, which should stay active
    to catch leaks in this integration.
    """
    # The adapters are mocked as Linux ones, whose history needs D-Bus (absent on macOS).
    with patch("bluetooth_adapters.systems.linux.LinuxAdapters.history", {}):
        yield
    get_manager().async_stop()


@pytest.fixture(autouse=True)
def auto_enable_bluetooth(stop_bluetooth_manager: None, enable_bluetooth: None) -> None:
    """Run Home Assistant's bluetooth integration without real adapters."""


@pytest.fixture(autouse=True)
def no_discovery(request: pytest.FixtureRequest) -> Generator[None]:
    """Keep adverts from starting config flows, unless marked with real_discovery."""
    if request.node.get_closest_marker("real_discovery"):
        yield
        return
    with patch(
        "homeassistant.components.bluetooth.manager.discovery_flow.async_create_flow"
    ):
        yield


@pytest.fixture
def machine() -> Generator[FakeMachine]:
    """Replace the connection to the machine."""
    fake = FakeMachine()
    with patch(
        "custom_components.jura.connection.JuraMachine.from_ble_device",
        fake.from_ble_device,
    ):
        yield fake

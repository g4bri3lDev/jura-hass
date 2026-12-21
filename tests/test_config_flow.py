"""Tests for the config flow."""

from collections.abc import Generator
from unittest.mock import AsyncMock, patch

from bleak.exc import BleakError
from homeassistant.config_entries import SOURCE_BLUETOOTH, SOURCE_USER, ConfigFlowResult
from homeassistant.const import CONF_ADDRESS, CONF_PIN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from py_jura import InvalidPinError, MachineDisconnectedError
import pytest

from custom_components.jura.const import CONF_ARTICLE_NUMBER, DOMAIN

from . import (
    ADDRESS,
    ARTICLE_NUMBER,
    E8_DATA,
    MANUFACTURER_ID,
    NAME,
    PIN_MANUFACTURER_ID,
    inject_advert,
    make_entry,
    service_info,
)

ENTRY_DATA = {CONF_ADDRESS: ADDRESS, CONF_ARTICLE_NUMBER: ARTICLE_NUMBER}
UNKNOWN_MODEL = {MANUFACTURER_ID: E8_DATA[:4] + b"\x01\x00" + E8_DATA[6:]}
PIN_DATA = {PIN_MANUFACTURER_ID: E8_DATA}

pytestmark = pytest.mark.usefixtures("mock_setup_entry", "machine")


@pytest.fixture
def mock_setup_entry() -> Generator[AsyncMock]:
    with patch("custom_components.jura.async_setup_entry", return_value=True) as mock:
        yield mock


@pytest.fixture(autouse=True)
def active_scan() -> Generator[AsyncMock]:
    with patch("custom_components.jura.config_flow.async_request_active_scan") as mock:
        yield mock


async def discover(hass: HomeAssistant, manufacturer_data=None) -> ConfigFlowResult:
    inject_advert(hass, manufacturer_data)
    return await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_BLUETOOTH},
        data=service_info(manufacturer_data),
    )


async def submit(hass: HomeAssistant, result, data=None) -> ConfigFlowResult:
    return await hass.config_entries.flow.async_configure(result["flow_id"], data or {})


async def test_discovery(hass, machine, active_scan) -> None:
    result = await discover(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "bluetooth_confirm"
    assert machine.sessions == 0  # nothing is contacted before the user confirms
    result = await submit(hass, result)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "E8"
    assert result["data"] == ENTRY_DATA
    assert result["result"].unique_id == ADDRESS
    assert machine.sessions == 1
    active_scan.assert_not_called()


async def test_discovery_without_manufacturer_data(hass, active_scan) -> None:
    result = await discover(hass, {})
    assert result["step_id"] == "bluetooth_confirm"

    result = await submit(hass, result)
    assert result["errors"] == {"base": "cannot_identify"}
    active_scan.assert_awaited_once()

    active_scan.side_effect = lambda hass, *_: inject_advert(hass)
    result = await submit(hass, result)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == ENTRY_DATA


async def test_unsupported_model(hass) -> None:
    result = await discover(hass, UNKNOWN_MODEL)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_supported"


async def test_unsupported_model_found_by_active_scan(hass, active_scan) -> None:
    result = await discover(hass, {})
    active_scan.side_effect = lambda hass, *_: inject_advert(hass, UNKNOWN_MODEL)
    result = await submit(hass, result)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_supported"


async def test_pin(hass, machine) -> None:
    result = await submit(hass, await discover(hass, PIN_DATA))
    assert result["step_id"] == "pin"
    assert machine.opened_with == []

    result = await submit(hass, result, {CONF_PIN: "12a4"})
    assert result["errors"] == {CONF_PIN: "invalid_pin"}
    assert machine.opened_with == []

    machine.error = InvalidPinError("rejected")
    result = await submit(hass, result, {CONF_PIN: "9999"})
    assert result["errors"] == {CONF_PIN: "invalid_auth"}

    machine.error = None
    result = await submit(hass, result, {CONF_PIN: "0123"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {**ENTRY_DATA, CONF_PIN: "0123"}
    assert machine.opened_with[-1]["pin"] == "0123"


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (BleakError("no"), "cannot_connect"),
        (MachineDisconnectedError("no"), "cannot_connect"),
        (TimeoutError(), "cannot_connect"),
        (RuntimeError("bug"), "unknown"),
    ],
)
async def test_connection_errors_recover(hass, machine, error, key) -> None:
    result = await discover(hass)
    machine.error = error
    result = await submit(hass, result)
    assert result["errors"] == {"base": key}
    machine.error = None
    result = await submit(hass, result)
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.real_discovery
async def test_home_assistant_discovers_the_machine(hass) -> None:
    inject_advert(hass, {}, name="Something else", address="AA:BB:CC:DD:EE:02")
    inject_advert(hass, {})
    await hass.async_block_till_done(wait_background_tasks=True)
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["step_id"] for flow in flows] == ["bluetooth_confirm"]
    assert flows[0]["context"]["unique_id"] == ADDRESS


async def test_already_configured(hass) -> None:
    make_entry().add_to_hass(hass)
    result = await discover(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def start_user_flow(hass: HomeAssistant) -> ConfigFlowResult:
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )


async def test_user_flow(hass, machine) -> None:
    configured = "AA:BB:CC:DD:EE:01"
    entry = make_entry()
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, unique_id=configured)
    inject_advert(hass)
    inject_advert(hass, address=configured)
    inject_advert(hass, {}, name="Something else", address="AA:BB:CC:DD:EE:02")
    result = await start_user_flow(hass)
    assert result["step_id"] == "user"
    options = result["data_schema"].schema[CONF_ADDRESS].container
    assert options == {ADDRESS: f"E8 ({ADDRESS})"}
    result = await submit(hass, result, {CONF_ADDRESS: ADDRESS})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == ENTRY_DATA


async def test_user_flow_shows_name_until_identified(hass) -> None:
    inject_advert(hass, {})
    result = await start_user_flow(hass)
    options = result["data_schema"].schema[CONF_ADDRESS].container
    assert options == {ADDRESS: f"{NAME} ({ADDRESS})"}
    result = await submit(hass, result, {CONF_ADDRESS: ADDRESS})
    assert result["errors"] == {"base": "cannot_identify"}


async def test_user_flow_with_pin(hass) -> None:
    inject_advert(hass, PIN_DATA)
    result = await start_user_flow(hass)
    result = await submit(hass, result, {CONF_ADDRESS: ADDRESS})
    assert result["step_id"] == "pin"
    result = await submit(hass, result, {CONF_PIN: "1234"})
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_no_devices(hass) -> None:
    result = await start_user_flow(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "no_devices_found"


async def test_reauth(hass, machine) -> None:
    entry = make_entry("1111")
    entry.add_to_hass(hass)
    inject_advert(hass, PIN_DATA)
    result = await entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    machine.error = InvalidPinError("rejected")
    result = await submit(hass, result, {CONF_PIN: "2222"})
    assert result["errors"] == {CONF_PIN: "invalid_auth"}
    machine.error = None
    result = await submit(hass, result, {CONF_PIN: "3333"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.data == {**ENTRY_DATA, CONF_PIN: "3333"}


async def test_reauth_while_off(hass) -> None:
    entry = make_entry("1111")
    entry.add_to_hass(hass)
    result = await entry.start_reauth_flow(hass)
    result = await submit(hass, result, {CONF_PIN: "3333"})
    assert result["errors"] == {"base": "cannot_connect"}

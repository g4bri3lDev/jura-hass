"""Tests for the status logic."""

from py_jura import Alert, BrewProgress
from py_jura.machines import MACHINES
import pytest

from custom_components.jura.status import JuraStatus, derive_status

ALERTS = MACHINES[15084].alerts


def alerts(*bits: int) -> list[Alert]:
    return [ALERTS[bit] for bit in bits]


@pytest.mark.parametrize(
    ("bits", "expected"),
    [
        ([13, 36, 37], JuraStatus.READY),  # recorded from an idle E8
        ([], JuraStatus.READY),
        ([1], JuraStatus.FILL_WATER),
        ([2, 1], JuraStatus.FILL_WATER),  # the most urgent wins
        ([2], JuraStatus.EMPTY_GROUNDS),
        ([3], JuraStatus.EMPTY_TRAY),
        ([0], JuraStatus.INSERT_TRAY),
        ([10], JuraStatus.NO_BEANS),  # not blocking, but shown
        ([30], JuraStatus.NEEDS_ATTENTION),
        ([30, 3], JuraStatus.EMPTY_TRAY),
        ([12], JuraStatus.STARTING),
        ([17], JuraStatus.STARTING),
        ([17, 30], JuraStatus.NEEDS_ATTENTION),
    ],
)
def test_alerts(bits: list[int], expected: JuraStatus) -> None:
    assert derive_status(alerts(*bits)) is expected


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (0x39, JuraStatus.STARTING),
        (0x3C, JuraStatus.BREWING),
        (0x3E, JuraStatus.DONE),
        (0x24, JuraStatus.DONE),
        (0x25, JuraStatus.BREWING),
        (0x00, JuraStatus.READY),
        (0x2A, JuraStatus.READY),
    ],
)
def test_progress(state: int, expected: JuraStatus) -> None:
    assert derive_status(alerts(13), BrewProgress(state, 4)) is expected


def test_alert_beats_progress() -> None:
    assert derive_status(alerts(1), BrewProgress(0x3C, 4)) is JuraStatus.FILL_WATER


def test_please_wait_does_not_hide_progress() -> None:
    assert derive_status(alerts(17), BrewProgress(0x3C, 4)) is JuraStatus.BREWING

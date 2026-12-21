"""Reduce the machine's alerts and brew progress to one status."""

from collections.abc import Iterable
from enum import StrEnum

from py_jura import Alert, BrewProgress


class JuraStatus(StrEnum):
    """What the machine is doing or needs, most urgent first."""

    FILL_WATER = "fill_water"
    EMPTY_GROUNDS = "empty_grounds"
    EMPTY_TRAY = "empty_tray"
    INSERT_TRAY = "insert_tray"
    NO_BEANS = "no_beans"
    NEEDS_ATTENTION = "needs_attention"
    STARTING = "starting"
    BREWING = "brewing"
    DONE = "done"
    READY = "ready"


# Shown by name, whether or not the machine definition marks them as blocking.
_NAMED_ALERTS = (
    JuraStatus.FILL_WATER,
    JuraStatus.EMPTY_GROUNDS,
    JuraStatus.EMPTY_TRAY,
    JuraStatus.INSERT_TRAY,
    JuraStatus.NO_BEANS,
)

# The machine is busy by itself; there is nothing for a person to do.
_BUSY_ALERTS = {"heating_up", "please_wait"}

_PROGRESS_STARTING = 0x39


def derive_status(
    alerts: Iterable[Alert], progress: BrewProgress | None = None
) -> JuraStatus:
    """Return the most urgent status."""
    active = {alert.key: alert for alert in alerts}
    for status in _NAMED_ALERTS:
        if status in active:
            return status
    if any(alert.blocking for key, alert in active.items() if key not in _BUSY_ALERTS):
        return JuraStatus.NEEDS_ATTENTION
    if progress is not None and not progress.is_idle:
        if progress.is_done:
            return JuraStatus.DONE
        if progress.state == _PROGRESS_STARTING:
            return JuraStatus.STARTING
        return JuraStatus.BREWING
    if active.keys() & _BUSY_ALERTS:
        return JuraStatus.STARTING
    return JuraStatus.READY

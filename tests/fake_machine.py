"""A stand-in for py-jura's JuraMachine with values recorded from an E8."""

import asyncio
from dataclasses import dataclass, field
from types import TracebackType
from typing import Any, Self

from py_jura import (
    BrewProgress,
    MachineInfo,
    MachineNotReadyError,
    MachineStats,
    MachineStatus,
    MaintenanceStats,
    Product,
)
from py_jura.machines import MACHINES

from . import ARTICLE_NUMBER

DEFINITION = MACHINES[ARTICLE_NUMBER]


@dataclass
class FakeMachine:
    """Counts sessions and calls; raises `error` when connecting or `read_error` later."""

    alert_bits: set[int] = field(default_factory=lambda: {13, 36, 37})
    initialized: bool = True
    # Reported before a drink is ordered, and then one after the other
    progress_before: BrewProgress = field(default_factory=lambda: BrewProgress(0, 0))
    progress: list[BrewProgress | Exception] = field(default_factory=list)
    stats: MachineStats = field(
        default_factory=lambda: MachineStats(
            total_count=8737,
            product_counts={
                Product.RISTRETTO: 4,
                Product.ESPRESSO: 61,
                Product.COFFEE: 7626,
                Product.CAPPUCCINO: 268,
            },
        )
    )
    percentages: dict[str, int] = field(
        default_factory=lambda: {"cleaning": 20, "filter_change": 30}
    )
    error: Exception | None = None
    read_error: Exception | None = None
    brew_error: Exception | None = None
    stats_gate: asyncio.Event | None = None
    brew_gate: asyncio.Event | None = None
    brew_waiting: bool = False
    calls: list[str] = field(default_factory=list)
    brews: list[tuple[Product, dict[str, Any]]] = field(default_factory=list)
    opened_with: list[dict[str, Any]] = field(default_factory=list)
    sessions: int = 0
    open_sessions: int = 0
    max_open_sessions: int = 0

    def from_ble_device(self, ble_device: Any, adv_data: Any, **kwargs: Any) -> Self:
        self.opened_with.append({"adv_data": adv_data, **kwargs})
        return self

    async def __aenter__(self) -> Self:
        await asyncio.sleep(0)
        if self.error is not None:
            raise self.error
        self.sessions += 1
        self.open_sessions += 1
        self.max_open_sessions = max(self.max_open_sessions, self.open_sessions)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.open_sessions -= 1

    async def _call(self, name: str) -> None:
        assert self.open_sessions == 1
        self.calls.append(name)
        await asyncio.sleep(0)
        if self.read_error is not None:
            raise self.read_error

    async def get_status(self) -> MachineStatus:
        await self._call("get_status")
        return MachineStatus(
            [DEFINITION.alerts[b] for b in sorted(self.alert_bits)],
            initialized=self.initialized,
        )

    async def get_progress(self) -> BrewProgress:
        await self._call("get_progress")
        if not self.brews:
            return self.progress_before
        progress = self.progress.pop(0) if self.progress else BrewProgress(0, 0)
        if isinstance(progress, Exception):
            raise progress
        return progress

    async def get_stats(self) -> MachineStats:
        await self._call("get_stats")
        if self.stats_gate is not None:
            await self.stats_gate.wait()
        return self.stats

    async def get_maintenance(self) -> MaintenanceStats:
        await self._call("get_maintenance")
        return MaintenanceStats(
            counters={"cleaning": 80}, percentages=dict(self.percentages)
        )

    async def get_about(self) -> MachineInfo:
        await self._call("get_about")
        return MachineInfo(bluefrog_version="V05.08F", machine_version="EF533M V01.18")

    async def brew(self, product: Product, **options: Any) -> None:
        await self._call("brew")
        if self.brew_gate is not None:
            self.brew_waiting = True
            await self.brew_gate.wait()
        if self.brew_error is not None:
            raise self.brew_error
        if not self.initialized:
            raise MachineNotReadyError("not ready")
        self.brews.append((product, options))

    async def shutdown(self) -> None:
        await self._call("shutdown")

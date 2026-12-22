"""Sensors for JURA."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import override

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import CONF_ADDRESS, PERCENTAGE, EntityCategory, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from py_jura import Product
from py_jura.machines import MACHINES

from .const import CONF_ARTICLE_NUMBER, DOMAIN
from .coordinator import (
    JuraConfigEntry,
    JuraStatistics,
    JuraStatisticsCoordinator,
    JuraStatusCoordinator,
)
from .entity import JuraEntity
from .status import JuraStatus

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class JuraStatisticsDescription(SensorEntityDescription):
    """Describes a sensor based on the statistics."""

    value_fn: Callable[[JuraStatistics], int | None]


STATUS = SensorEntityDescription(
    key="status",
    translation_key="status",
    device_class=SensorDeviceClass.ENUM,
    options=[status.value for status in JuraStatus],
)

TOTAL_DRINKS = JuraStatisticsDescription(
    key="total_drinks",
    translation_key="total_drinks",
    state_class=SensorStateClass.TOTAL_INCREASING,
    value_fn=lambda data: data.counts.total_count,
)


def _remaining(key: str, maintenance: str) -> JuraStatisticsDescription:
    def value(data: JuraStatistics) -> int | None:
        # The machine counts up to 100, when the maintenance is due
        used = data.maintenance.percentages.get(maintenance)
        return None if used is None else 100 - used

    return JuraStatisticsDescription(
        key=key,
        translation_key=key,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=value,
    )


CLEANING = _remaining("cleaning_remaining", "cleaning")
FILTER = _remaining("filter_remaining", "filter_change")
DESCALING = _remaining("descaling_remaining", "decalc")


def _drink_count(product: Product) -> JuraStatisticsDescription:
    key = f"count_{product.name.lower()}"
    return JuraStatisticsDescription(
        key=key,
        translation_key=key,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False,
        value_fn=lambda data: data.counts.product_counts.get(product),
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: JuraConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    runtime = entry.runtime_data
    products = MACHINES[entry.data[CONF_ARTICLE_NUMBER]].products
    async_add_entities(
        [
            JuraStatusSensor(entry, runtime.status),
            *(
                JuraStatisticsSensor(entry, runtime.statistics, description)
                for description in (
                    TOTAL_DRINKS,
                    CLEANING,
                    FILTER,
                    *map(_drink_count, products),
                )
            ),
        ]
    )

    # Not every machine reports descaling, so its sensor waits for the first value. If it
    # existed before, it is created right away to restore its value while the machine is off.
    descaling_added = False

    @callback
    def _add_descaling(known: bool = False) -> None:
        nonlocal descaling_added
        data = runtime.statistics.data_or_none
        if descaling_added or not (
            known or (data is not None and DESCALING.value_fn(data) is not None)
        ):
            return
        descaling_added = True
        async_add_entities([JuraStatisticsSensor(entry, runtime.statistics, DESCALING)])

    unique_id = f"{entry.data[CONF_ADDRESS]}_{DESCALING.key}"
    _add_descaling(
        er.async_get(hass).async_get_entity_id(Platform.SENSOR, DOMAIN, unique_id)
        is not None
    )
    entry.async_on_unload(runtime.statistics.async_add_listener(_add_descaling))


class JuraStatusSensor(
    JuraEntity, CoordinatorEntity[JuraStatusCoordinator], SensorEntity
):
    """What the machine is doing or needs."""

    def __init__(
        self, entry: JuraConfigEntry, coordinator: JuraStatusCoordinator
    ) -> None:
        """Initialize the sensor."""
        CoordinatorEntity.__init__(self, coordinator)
        JuraEntity.__init__(self, entry, STATUS)

    @property
    @override
    def available(self) -> bool:
        """Return whether the status is current: an old one would mislead."""
        return (
            super().available
            and self._presence.is_on
            and self.coordinator.data_or_none is not None
        )

    @property
    @override
    def native_value(self) -> JuraStatus | None:
        """Return the status."""
        return self.coordinator.data_or_none


class JuraStatisticsSensor(
    JuraEntity, CoordinatorEntity[JuraStatisticsCoordinator], RestoreSensor
):
    """A count or percentage that stays valid while the machine is off."""

    entity_description: JuraStatisticsDescription
    _attr_native_value: int | None = None

    def __init__(
        self,
        entry: JuraConfigEntry,
        coordinator: JuraStatisticsCoordinator,
        description: JuraStatisticsDescription,
    ) -> None:
        """Initialize the sensor."""
        CoordinatorEntity.__init__(self, coordinator)
        JuraEntity.__init__(self, entry, description)

    @override
    async def async_added_to_hass(self) -> None:
        """Restore the last value unless the machine was already read."""
        await super().async_added_to_hass()
        if self.coordinator.data_or_none is not None:
            self._update_value()
        elif (last := await self.async_get_last_sensor_data()) is not None and (
            isinstance(last.native_value, int)
        ):
            self._attr_native_value = last.native_value

    @callback
    def _update_value(self) -> None:
        data = self.coordinator.data_or_none
        if data is not None:
            self._attr_native_value = self.entity_description.value_fn(data)

    @callback
    @override
    def _handle_coordinator_update(self) -> None:
        self._update_value()
        super()._handle_coordinator_update()

    @property
    @override
    def available(self) -> bool:
        """Return whether a value is known, whether or not the machine is on."""
        return self._attr_native_value is not None

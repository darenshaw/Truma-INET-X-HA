"""Sensor platform: every bus parameter the table presents as a sensor."""

from __future__ import annotations

import json
from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    Platform,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import LOGGER
from .coordinator import TrumaConfigEntry, TrumaCoordinator
from .entity import TrumaEntity, TrumaParamEntity, async_add_rows
from .profiles import Row, native, presented_raw
from .truma.const import DEV_PANEL

# Home Assistant refuses a state longer than this.
_MAX_STATE = 255

# Entities are coordinator-driven and have no update() method, so Home
# Assistant would create no semaphore anyway; stated explicitly.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TrumaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up Truma sensors."""
    coordinator = entry.runtime_data
    # Like the connection sensor, these describe the link rather than the bus,
    # so they exist from setup and stay available while the link is down --
    # which is exactly when they are wanted (issue #28).
    async_add_entities(
        cls(coordinator)
        for cls in (
            TrumaLastDisconnectSensor,
            TrumaLastDisconnectReasonSensor,
            TrumaFailedConnectsSensor,
            TrumaConnectedViaSensor,
            TrumaSignalStrengthSensor,
        )
    )
    async_add_rows(
        coordinator,
        async_add_entities,
        Platform.SENSOR,
        lambda addr, topic, param, row: TrumaSensor(
            coordinator, addr, topic, param, row
        ),
    )
    async_add_raw(coordinator, async_add_entities)


@callback
def async_add_raw(
    coordinator: TrumaCoordinator,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """A raw sensor for every parameter the table does not present.

    Built on the same evidence as a row -- the device publishing the
    parameter -- and after the same wait for the device's name, so the entity
    id carries the device's name rather than its address. Never on the
    placeholder device: a raw view of hardware that is not there is nothing.
    """
    made: set[tuple[int, str]] = set()

    @callback
    def _check() -> None:
        new: list[TrumaRawSensor] = []
        for addr, device in list(coordinator.data.devices.items()):
            if not coordinator.device_is_named(addr):
                continue
            for key in list(device.params):
                if (addr, key) in made:
                    continue
                topic, _, param = key.partition(".")
                if not param or not presented_raw(topic, param):
                    continue
                made.add((addr, key))
                new.append(TrumaRawSensor(coordinator, addr, topic, param))
        if new:
            async_add_entities(new)

    _check()
    unsub = coordinator.async_add_listener(_check)
    coordinator.config_entry.async_on_unload(unsub)


class TrumaRawSensor(TrumaEntity, SensorEntity):
    """One unmapped bus parameter, shown as the device sent it.

    Off by default and diagnostic, so that a panel publishing a hundred of
    them clutters nothing until somebody goes looking -- and then everything
    is there, on the device that sent it, without a diagnostics download.
    Read-only: writing a parameter nobody has measured is how an appliance
    gets told something it did not expect.
    """

    _attr_translation_key = "raw_parameter"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(
        self,
        coordinator: TrumaCoordinator,
        addr: int,
        topic: str,
        param: str,
    ) -> None:
        """Initialize for one device and parameter."""
        # Its own identity, apart from any row's. If the table later grows a
        # row for this parameter, that entity is new rather than inheriting
        # this one's registry entry -- which would carry "disabled" across.
        super().__init__(coordinator, addr, f"{topic}.{param}_raw")
        self._topic = topic
        self._param = param
        self._attr_translation_placeholders = {"parameter": f"{topic}.{param}"}

    @property
    def native_value(self) -> int | float | str | None:
        """The wire value: a number as a number, anything else as text."""
        value = self.device.get(self._topic, self._param)
        if value is None:
            return None
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, (int, float)):
            return value
        if isinstance(value, str):
            text = value
        else:
            # A structure. Its compact JSON is the state, so it can be read at
            # a glance; the structure itself is in the attributes.
            text = json.dumps(value, separators=(",", ":"), default=str)
        return text if len(text) <= _MAX_STATE else text[: _MAX_STATE - 1] + "…"

    @property
    def extra_state_attributes(self) -> dict:
        """Where the value came from, and what the device said about it."""
        meta = self.device.meta(self._topic, self._param)
        attrs: dict = {
            "topic": self._topic,
            "parameter": self._param,
            "bus_address": f"0x{self._addr:04X}",
        }
        for key in ("type", "min", "max", "enum"):
            if key in meta:
                attrs[key] = meta[key]
        writable = self.device.writable(self._topic, self._param)
        attrs["writable_on_device"] = writable is not False
        value = self.device.get(self._topic, self._param)
        if isinstance(value, (list, dict)):
            attrs["value"] = value
        return attrs


class TrumaSensor(TrumaParamEntity, SensorEntity):
    """One bus parameter, read."""

    def __init__(
        self,
        coordinator: TrumaCoordinator,
        addr: int,
        topic: str,
        param: str,
        row: Row,
    ) -> None:
        """Initialize from the row."""
        super().__init__(coordinator, addr, topic, param, row)
        self._attr_device_class = row.device_class
        self._attr_state_class = row.state_class
        self._attr_native_unit_of_measurement = row.unit
        self._attr_suggested_display_precision = row.precision
        if row.labels is not None:
            self._attr_options = list(row.labels.values())
        self._reported_unpresentable = False
        self._reported_unnamed: set[str] = set()

    @property
    def extra_state_attributes(self) -> dict | None:
        """What the row carries beside its state, if it carries anything.

        For a parameter whose wire value is a structure: the state is the one
        number worth looking up, and the rest of what the appliance said about
        it belongs beside that number rather than in a second entity nobody
        would think to look at.
        """
        if self.row.attrs is None:
            return None
        return self.row.attrs(self.value) or None

    # Deliberately not a property that hides an empty result: a row that
    # builds attributes at all returns the same keys every time it has a
    # value to build them from, so that what reads them never has to ask
    # which shape it got.

    def _named(self, value: object) -> str | None:
        """The row's name for a value the device sent, or nothing.

        An ENUM sensor may only ever be in one of the states it declared:
        Home Assistant rejects anything else from inside the state write,
        which is once per coordinator update forever. So a value the row has
        no name for reads unknown -- and it is still in the attributes, where
        whoever goes looking for the fourth state can see the number that
        produced it.
        """
        assert self.row.labels is not None
        if isinstance(value, int) and not isinstance(value, bool):
            named = self.row.labels.get(value)
            if named is not None:
                return named
        # Keyed by repr, because the value that turns up unnamed is not
        # necessarily one a set will take -- the parameter that taught us to
        # expect the unexpected here was a list.
        seen = repr(value)
        if value is not None and seen not in self._reported_unnamed:
            self._reported_unnamed.add(seen)
            LOGGER.warning(
                "Truma %s.%s at 0x%04X reported %r, which the %s row has no "
                "name for; the sensor reads unknown and carries the value in "
                "its attributes. Please report it -- named values are %s",
                self._topic,
                self._param,
                self._addr,
                value,
                self.row.translation_key,
                sorted(int(key) for key in self.row.labels),
            )
        return None

    @property
    def native_value(self) -> float | int | str | datetime | None:
        """The device's own value for the parameter, in the row's unit."""
        value = self.value
        if value is None:
            return None
        value = native(self.row, value)
        if self.row.labels is not None:
            return self._named(value)
        # datetime among them for the TIMESTAMP device class, which is the
        # one that wants an object rather than a number: a row carrying a
        # wire epoch reduces it to an aware datetime and Home Assistant
        # renders it in the user's own timezone.
        if value is None or isinstance(value, (int, float, str, datetime)):
            return value  # type: ignore[return-value]

        # A parameter whose wire value is a structure, presented by a row that
        # does not reduce it to one value. Home Assistant raises on that from
        # inside the state write, which means once per coordinator update
        # forever -- measured on the van, where NrFreeSlots turned out to be a
        # list of per-device-kind counts and filled the log with tracebacks.
        # The reading is missing either way; this makes it missing quietly,
        # and says which row to go and fix.
        if not self._reported_unpresentable:
            self._reported_unpresentable = True
            LOGGER.warning(
                "Truma %s.%s at 0x%04X is %s, which the %s row presents as a "
                "single value; the sensor will read unknown until the row "
                "reduces it",
                self._topic,
                self._param,
                self._addr,
                type(value).__name__,
                self.row.translation_key,
            )
        return None


class _TrumaLinkSensor(TrumaEntity, SensorEntity):
    """A figure about the BLE link, read from the coordinator's history."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _gate_on_connected = False  # about the link itself, so never gated on it
    _link_entity = True
    _key = ""

    def __init__(self, coordinator: TrumaCoordinator) -> None:
        """Initialize on the panel's device."""
        super().__init__(coordinator, DEV_PANEL, self._key)


class TrumaLastDisconnectSensor(_TrumaLinkSensor):
    """When the link last dropped (not counting a stop or a finished poll)."""

    _key = _attr_translation_key = "last_disconnect"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self) -> datetime | None:
        return self.coordinator.history.last_disconnect_at


class TrumaLastDisconnectReasonSensor(_TrumaLinkSensor):
    """Why the link last dropped, in the session's own words."""

    _key = _attr_translation_key = "last_disconnect_reason"

    @property
    def native_value(self) -> str | None:
        reason = self.coordinator.history.last_disconnect_reason
        return reason[:_MAX_STATE] if reason else None


class TrumaFailedConnectsSensor(_TrumaLinkSensor):
    """Connect attempts that failed since the last one that worked."""

    _key = _attr_translation_key = "failed_connects"
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int:
        return self.coordinator.history.failed_in_a_row


class TrumaConnectedViaSensor(_TrumaLinkSensor):
    """The adapter or proxy that carried the last session that came up."""

    _key = _attr_translation_key = "connected_via"

    @property
    def native_value(self) -> str | None:
        via = self.coordinator.history.connected_via
        return via[:_MAX_STATE] if via else None


class TrumaSignalStrengthSensor(_TrumaLinkSensor):
    """The panel's signal at the last connect or failed attempt, in dBm.

    Taken from the scanner hearing it best at that moment, so it moves with
    the record rather than with every advert. Off by default, as Home
    Assistant does for signal-strength sensors.
    """

    _key = _attr_translation_key = "signal_strength"
    _attr_device_class = SensorDeviceClass.SIGNAL_STRENGTH
    _attr_native_unit_of_measurement = SIGNAL_STRENGTH_DECIBELS_MILLIWATT
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_registry_enabled_default = False

    @property
    def native_value(self) -> int | None:
        return self.coordinator.history.rssi

#!/usr/bin/env python3
"""Offline checks for the raw view of parameters the table does not present.

Taken from the van's own diagnostics (2026-12-15): an iNet X panel at 0x0101
and an Alde Compact 3020 HE at 0x0404. Of what they publish, these have no
row and are not read by the climate entity::

    Temperature.External     103                         (panel)
    Panel.Language           0      [t110]               (panel)
    Panel.ErrCatVer          "2026.5.27.95637"           (panel)
    AirHeating.Location      1      [t109]               (Alde)

What it pins:

1. an unmapped parameter becomes one raw sensor, on the device that sent it,
   diagnostic and off by default,
2. a parameter with a row, one the climate entity reads, a housekeeping topic
   and a command get no raw sensor,
3. numbers stay numbers, text stays text, a structure is shown as compact
   JSON with the structure itself in the attributes, and nothing exceeds the
   255 characters Home Assistant accepts,
4. the attributes say where the value came from and what the device said
   about it,
5. a raw sensor's identity is its own, so a row added later for the same
   parameter does not inherit its disabled registry entry,
6. it waits for the device's name like every other entity,
7. its name and icon exist.

Run: ``python3 tests/test_raw_parameters.py``
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stubs  # noqa: E402

SRC = stubs.SRC

PANEL = 0x0101
ALDE = 0x0404

stubs.install_homeassistant()
BUS = stubs.load("bus")
stubs.load("const")
stubs.mod("truma_pkg.coordinator", TrumaCoordinator=object, TrumaConfigEntry=object)
PROFILES = stubs.load("profiles")
stubs.load("entity")
SENSOR = stubs.load("sensor")


def _coordinator() -> stubs.FakeCoordinator:
    return stubs.FakeCoordinator(BUS.Bus())


def _raw(entities) -> dict[str, object]:
    return {
        e._attr_translation_placeholders["parameter"]: e
        for e in entities
        if getattr(e, "_attr_translation_key", None) == "raw_parameter"
    }


def _the_van(coordinator) -> None:
    coordinator.report("Identify", "Name", "iNet X Panel", PANEL)
    coordinator.report("Identify", "Name", "Alde Compact 3020 HE", ALDE)
    coordinator.report("Identify", "Supplier", "Alde", ALDE)
    # Unmapped: these four should be raw.
    coordinator.report("Temperature", "External", 103, PANEL)
    coordinator.describe("Panel", "Language", PANEL, type=110, v=0)
    coordinator.report("Panel", "ErrCatVer", "2026.5.27.95637", PANEL)
    coordinator.describe("AirHeating", "Location", ALDE, type=109, v=1)
    # Mapped, read by the climate entity, housekeeping, or a command: not raw.
    coordinator.report("Eol", "Vcc12", 14883, PANEL)
    coordinator.report("AirHeating", "TgtTemp", 200, ALDE)
    coordinator.report("RoomClimate", "Mode", 0, PANEL)
    coordinator.report("Install", "Status", 0, PANEL)
    coordinator.report("TimerConfig", "LastUpdate", 1795959050, PANEL)
    coordinator.report("System", "Beep", [{"f": 0, "d": 0}] * 10, PANEL)


def test_unmapped_parameters_get_one_raw_sensor_each() -> None:
    coordinator = _coordinator()
    sensors = stubs.setup_platform(SENSOR, coordinator)
    _the_van(coordinator)

    raw = _raw(sensors)
    assert set(raw) == {
        "Temperature.External",
        "Panel.Language",
        "Panel.ErrCatVer",
        "AirHeating.Location",
    }, sorted(raw)

    # On the device that sent it.
    assert raw["Temperature.External"]._addr == PANEL
    assert raw["AirHeating.Location"]._addr == ALDE

    for key, entity in raw.items():
        assert entity._attr_entity_category == "diagnostic", key
        assert entity._attr_entity_registry_enabled_default is False, key


def test_a_raw_sensor_is_made_once() -> None:
    coordinator = _coordinator()
    sensors = stubs.setup_platform(SENSOR, coordinator)
    _the_van(coordinator)
    coordinator.report("Temperature", "External", 98, PANEL)
    coordinator.report("Temperature", "External", 97, PANEL)

    names = [
        e._attr_translation_placeholders["parameter"]
        for e in sensors
        if getattr(e, "_attr_translation_key", None) == "raw_parameter"
    ]
    assert names.count("Temperature.External") == 1


def test_the_value_is_shown_as_it_arrived() -> None:
    coordinator = _coordinator()
    sensors = stubs.setup_platform(SENSOR, coordinator)
    _the_van(coordinator)
    raw = _raw(sensors)

    assert raw["Temperature.External"].native_value == 103
    assert raw["Panel.ErrCatVer"].native_value == "2026.5.27.95637"

    # A flag arrives as a bool from some decoders; it reads as a number, so it
    # graphs alongside the rest.
    coordinator.report("Temperature", "External", True, PANEL)
    assert raw["Temperature.External"].native_value == 1


def test_a_structure_is_compact_json_with_the_structure_beside_it() -> None:
    coordinator = _coordinator()
    sensors = stubs.setup_platform(SENSOR, coordinator)
    _the_van(coordinator)
    slots = [{"type": 12, "nrOfSlots": 1}, {"type": 9, "nrOfSlots": 2}]
    coordinator.report("Panel", "Mystery", slots, PANEL)

    mystery = _raw(sensors)["Panel.Mystery"]
    assert mystery.native_value == json.dumps(slots, separators=(",", ":"))
    assert mystery.extra_state_attributes["value"] == slots


def test_nothing_is_longer_than_home_assistant_accepts() -> None:
    coordinator = _coordinator()
    sensors = stubs.setup_platform(SENSOR, coordinator)
    _the_van(coordinator)
    coordinator.report("Panel", "Long", "x" * 1000, PANEL)
    coordinator.report("Panel", "LongList", list(range(500)), PANEL)

    raw = _raw(sensors)
    for key in ("Panel.Long", "Panel.LongList"):
        value = raw[key].native_value
        assert len(value) <= 255, (key, len(value))
        assert value.endswith("…"), key


def test_the_attributes_say_where_it_came_from() -> None:
    coordinator = _coordinator()
    sensors = stubs.setup_platform(SENSOR, coordinator)
    _the_van(coordinator)
    coordinator.describe(
        "Temperature", "External", PANEL, type=10, perm=0, min=-32768, max=32767, v=103
    )

    attrs = _raw(sensors)["Temperature.External"].extra_state_attributes
    assert attrs["topic"] == "Temperature"
    assert attrs["parameter"] == "External"
    assert attrs["bus_address"] == "0x0101"
    assert attrs["type"] == 10
    assert attrs["min"] == -32768
    assert attrs["max"] == 32767
    # perm 0 is the device saying it is a reading.
    assert attrs["writable_on_device"] is False
    # Not a structure, so no copy of it.
    assert "value" not in attrs

    # No perm at all is writable as far as the device is concerned -- see
    # Device.writable. The raw sensor still writes nothing.
    assert _raw(sensors)["Panel.Language"].extra_state_attributes[
        "writable_on_device"
    ] is True


def test_the_identity_is_its_own() -> None:
    coordinator = _coordinator()
    sensors = stubs.setup_platform(SENSOR, coordinator)
    _the_van(coordinator)

    language = _raw(sensors)["Panel.Language"]
    assert language._attr_unique_id.endswith("_0101_Panel.Language_raw")
    # Not what a row's sensor for the same parameter would be called, so a
    # row added later is a new entity rather than this one, disabled.
    assert not language._attr_unique_id.endswith("_sensor")


def test_it_waits_for_the_device_to_be_named() -> None:
    coordinator = _coordinator()
    coordinator.data.discovered = False
    sensors = stubs.setup_platform(SENSOR, coordinator)

    # The panel is named from the config entry and never waits, so this is
    # the appliance behind it.
    coordinator.report("AirHeating", "Location", 1, ALDE)
    assert "AirHeating.Location" not in _raw(sensors)

    coordinator.report("Identify", "Name", "Alde Compact 3020 HE", ALDE)
    assert "AirHeating.Location" in _raw(sensors)


def test_the_choice_of_what_is_raw() -> None:
    raw = PROFILES.presented_raw
    # No row, nothing reads it: raw.
    assert raw("AirHeating", "Location")
    # A row: not raw.
    assert not raw("Eol", "Vcc12")
    # The climate entity reads these: not raw.
    for param in ("Active", "Mode", "Temp", "TgtTemp"):
        assert not raw("AirHeating", param), param
        assert not raw("AirCooling", param), param
    assert not raw("AirCirculation", "FanLevel")
    # Housekeeping and commands: not raw.
    assert not raw("Identify", "SerialNr")
    assert not raw("TimerConfig", "Timer1")
    assert not raw("System", "FactoryReset")
    # A topic nobody here has seen: raw. That is the point.
    assert raw("SomeNewAppliance", "Whatever")


def test_it_is_named_and_iconed() -> None:
    base = Path(SRC)
    strings = json.loads((base / "strings.json").read_text())
    name = strings["entity"]["sensor"]["raw_parameter"]["name"]
    assert "{parameter}" in name
    for lang in ("en", "de"):
        tr = json.loads((base / "translations" / f"{lang}.json").read_text())
        assert "{parameter}" in tr["entity"]["sensor"]["raw_parameter"]["name"], lang
    icons = json.loads((base / "icons.json").read_text())
    assert icons["entity"]["sensor"]["raw_parameter"]["default"].startswith("mdi:")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for test in tests:
        test()
        print(f"ok  {test.__name__}")
    print(f"{len(tests)} passed")

#!/usr/bin/env python3
"""Offline checks for the power-unit, air-circulation and Aventa rows.

These parameters are not on this build's own bus. They come from
Moormerlander's ESPHome build of the same panel (esphome-truma-inetx), where a
Nordelettronica NE315 Gen2 power distribution unit and a Truma Aventa Compact
Plus 2nd gen publish them. What it pins:

1. each is built on the device that publishes it, with the right scale,
2. with "Only create entities for detected hardware" off, each one nothing
   publishes is a placeholder stand-in, grouped by the hardware it needs,
3. a stand-in for a panel timer stays on "Other", not "Timers (iNet X)",
4. every new key is named in all three languages and iconed.

Run: ``python3 tests/test_power_and_aventa_entities.py``
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stubs  # noqa: E402

SRC = stubs.SRC

POWER_UNIT = 0x0405
HEATER = 0x0201
AVENTA = 0x0801

stubs.install_homeassistant()
BUS = stubs.load("bus")
CONST = stubs.load("const")
stubs.mod("truma_pkg.coordinator", TrumaCoordinator=object, TrumaConfigEntry=object)
PROFILES = stubs.load("profiles")
stubs.load("entity")
SENSOR = stubs.load("sensor")
BINARY = stubs.load("binary_sensor")
SWITCH = stubs.load("switch")
NUMBER = stubs.load("number")

NOT_DETECTED = CONST.DEV_NOT_DETECTED

NEW_KEYS = {
    ("sensor", "leisure_battery_soc"): ("L1Bat", "SoC"),
    ("sensor", "leisure_battery_current"): ("L1Bat", "Current"),
    ("sensor", "leisure_battery_capacity"): ("L1Bat", "NomCapacity"),
    ("sensor", "leisure_battery_type"): ("L1Bat", "Type"),
    ("sensor", "solar_charging_current"): ("BatteryMngmt", "SolarCharging"),
    ("binary_sensor", "engine_running"): ("PowerSupply", "DPlus"),
    ("binary_sensor", "supply_12v"): ("PowerSupply", "12VPower"),
    ("binary_sensor", "main_switch_12v"): ("PowerSupply", "MainSwitch"),
    ("binary_sensor", "switch_outputs"): ("Switches", "Active"),
    ("binary_sensor", "air_circulation_active"): ("AirCirculation", "Active"),
    ("binary_sensor", "dehumidifying"): ("AirDehumid", "Active"),
    ("switch", "ambient_light"): ("AmbientLight", "Active"),
    ("number", "ambient_light_brightness"): ("AmbientLight", "LightStep"),
}


def _coordinator() -> stubs.FakeCoordinator:
    return stubs.FakeCoordinator(BUS.Bus())


def _by_param(entities, param: str, addr: int | None = None):
    for entity in entities:
        if getattr(entity, "_param", None) == param and (
            addr is None or entity._addr == addr
        ):
            return entity
    raise AssertionError(f"no entity for {param}")


def test_the_power_unit_reports_the_leisure_battery() -> None:
    coordinator = _coordinator()
    sensors = stubs.setup_platform(SENSOR, coordinator)
    binaries = stubs.setup_platform(BINARY, coordinator)
    coordinator.report("L1Bat", "SoC", 87, POWER_UNIT)
    coordinator.report("L1Bat", "Current", -12340, POWER_UNIT)
    coordinator.report("L1Bat", "NomCapacity", 100, POWER_UNIT)
    coordinator.report("L1Bat", "Type", 3, POWER_UNIT)
    coordinator.report("BatteryMngmt", "SolarCharging", 8500, POWER_UNIT)
    coordinator.report("PowerSupply", "DPlus", 1, POWER_UNIT)
    coordinator.report("PowerSupply", "12VPower", 1, POWER_UNIT)
    coordinator.report("PowerSupply", "MainSwitch", 0, POWER_UNIT)

    assert _by_param(sensors, "SoC").native_value == 87
    # Thousandths of an amp, negative while discharging.
    assert _by_param(sensors, "Current").native_value == -12.34
    assert _by_param(sensors, "NomCapacity").native_value == 100
    kind = _by_param(sensors, "Type")
    assert kind.native_value == "lifepo4"
    assert kind.native_value in kind._attr_options
    assert _by_param(sensors, "SolarCharging").native_value == 8.5
    assert _by_param(binaries, "DPlus").is_on is True
    assert _by_param(binaries, "12VPower").is_on is True
    assert _by_param(binaries, "MainSwitch").is_on is False


def test_air_circulation_standing_by_is_not_running() -> None:
    coordinator = _coordinator()
    binaries = stubs.setup_platform(BINARY, coordinator)
    coordinator.report("AirCirculation", "Active", 1, HEATER)
    fan = _by_param(binaries, "Active", HEATER)
    assert fan.is_on is True
    coordinator.report("AirCirculation", "Active", 2, HEATER)
    assert fan.is_on is False, "the Active family's 2 is standing by"


def test_the_aventa_light_and_dehumidifier() -> None:
    coordinator = _coordinator()
    binaries = stubs.setup_platform(BINARY, coordinator)
    switches = stubs.setup_platform(SWITCH, coordinator)
    numbers = stubs.setup_platform(NUMBER, coordinator)
    coordinator.report("AirDehumid", "Active", 1, AVENTA)
    coordinator.report("AmbientLight", "Active", 1, AVENTA)
    coordinator.report("AmbientLight", "LightStep", 40, AVENTA)

    assert _by_param(binaries, "Active", AVENTA).is_on is True
    assert _by_param(switches, "Active", AVENTA).is_on is True
    brightness = _by_param(numbers, "LightStep", AVENTA)
    assert brightness.native_value == 40


def test_unpublished_ones_are_not_detected_stand_ins() -> None:
    coordinator = _coordinator()
    coordinator.detected_only = False
    coordinator.data.update("AirHeating", "Temp", 215, HEATER)
    made = []
    for platform in (SENSOR, BINARY, SWITCH, NUMBER):
        made += stubs.setup_platform(platform, coordinator)
    stand_ins = {(e._topic, e._param) for e in made if e._addr == NOT_DETECTED}
    for key, wire in NEW_KEYS.items():
        assert wire in stand_ins, f"{key} has no Not detected stand-in"


def test_a_timer_stand_in_stays_on_not_detected() -> None:
    coordinator = _coordinator()
    coordinator.detected_only = False
    coordinator.data.update("AirHeating", "Temp", 215, HEATER)
    sensors = stubs.setup_platform(SENSOR, coordinator)
    count = _by_param(sensors, "TimerEnableCount", NOT_DETECTED)
    assert count._attr_device_info == coordinator.placeholder_device_info("other")


def test_stand_ins_are_grouped_by_the_hardware_they_need() -> None:
    coordinator = _coordinator()
    coordinator.detected_only = False
    coordinator.data.update("Panel", "Intst", 80, 0x0101)
    made = []
    for platform in (SENSOR, BINARY, SWITCH, NUMBER):
        made += stubs.setup_platform(platform, coordinator)
    expected = {
        ("L1Bat", "SoC"): "power",
        ("Switches", "Active"): "power",
        ("Switches", "FreshWaterPump"): "water",
        ("AirHeating", "Temp"): "combi",
        ("AmbientLight", "Active"): "aircon",
        ("FreshWater", "Level"): "water",
        ("TimerConfig", "TimerEnableCount"): "other",
    }
    seen = set()
    for entity in made:
        wire = (getattr(entity, "_topic", None), getattr(entity, "_param", None))
        if entity._addr != NOT_DETECTED or wire not in expected:
            continue
        group = expected[wire]
        assert entity._attr_device_info == coordinator.placeholder_device_info(group), wire
        # The id is unchanged by the move, so entity ids stay where they were.
        assert entity._attr_unique_id.startswith(f"{coordinator.unique_id}_FFFE_"), wire
        seen.add(wire)
    assert seen == set(expected), set(expected) - seen
    assert set(CONST.PLACEHOLDER_GROUPS) >= {
        CONST.placeholder_group(t, p) for (t, p) in PROFILES.ROWS
    }


def test_every_new_key_is_named_and_iconed() -> None:
    icons = json.loads((SRC / "icons.json").read_text())["entity"]
    for name in ("strings.json", "translations/en.json", "translations/de.json"):
        strings = json.loads((SRC / name).read_text())["entity"]
        for platform, key in NEW_KEYS:
            assert strings[platform][key]["name"], f"{name}: {key} has no name"
    for platform, key in NEW_KEYS:
        assert key in icons[platform], f"{key} has no icon"


if __name__ == "__main__":
    stubs.run_tests(globals(), "power unit and Aventa entities")

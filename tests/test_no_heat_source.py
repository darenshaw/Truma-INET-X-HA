#!/usr/bin/env python3
"""Offline checks for the warning that no heat source is switched on.

What it pins:

1. it needs both: every source off, and heating or hot water asked for,
2. a source the heater says it does not have is not one that is off,
3. a source not reported yet is not known, unless another one is on,
4. the sensor is built once, on the heater, whichever source arrives first.

Run: ``python3 tests/test_no_heat_source.py``
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stubs  # noqa: E402

stubs.install_homeassistant()
BUS = stubs.load("bus")
stubs.load("const")
stubs.mod("truma_pkg.coordinator", TrumaCoordinator=object, TrumaConfigEntry=object)
PROFILES = stubs.load("profiles")
stubs.load("entity")
SENSOR = stubs.load("binary_sensor")
PANEL, HEATER = 0x0101, 0x0404


def _missing(mode=3, water=0, missing=(), **sources):
    bus = BUS.Bus()
    if mode is not None:
        bus.update("RoomClimate", "Mode", mode, PANEL)
    bus.update("WaterHeating", "Active", water, HEATER)
    for param, value in sources.items():
        bus.update("EnergySrc", param, value, HEATER)
        if param in missing:
            bus.device(HEATER).param_meta[f"EnergySrc.{param}"] = {"avail": 0}
    return PROFILES.heat_source_missing(bus, bus.device(HEATER))


def test_when_it_warns() -> None:
    assert _missing(GasLevel=0, ElectricLevel=0) is True
    assert _missing(mode=0, water=2, GasLevel=0, ElectricLevel=0) is True, "hot water"
    assert _missing(mode=0, GasLevel=0, ElectricLevel=0) is False, "nothing is on"
    assert _missing(mode=5, GasLevel=0, ElectricLevel=0) is False, "fan needs no heat"
    assert _missing(GasLevel=1, ElectricLevel=0) is False
    assert _missing(GasLevel=0, ElectricLevel=3) is False
    assert _missing(DieselLevel=1, ElectricLevel=0) is False


def test_what_the_heater_has() -> None:
    assert _missing() is None
    assert _missing(GasLevel=0, DieselLevel=1, missing=("DieselLevel",)) is True
    assert _missing(GasLevel=0, missing=("GasLevel",)) is None
    assert _missing(GasLevel=0, ElectricLevel=None) is None
    assert _missing(GasLevel=1, ElectricLevel=None) is False


def test_the_sensor() -> None:
    coordinator = stubs.FakeCoordinator(BUS.Bus())
    built = stubs.setup_platform(SENSOR, coordinator)
    coordinator.report("EnergySrc", "ElectricLevel", 0, HEATER)
    coordinator.report("EnergySrc", "GasLevel", 0, HEATER)
    coordinator.report("RoomClimate", "Mode", 3, PANEL)
    ours = [e for e in built if isinstance(e, SENSOR.TrumaNoHeatSourceSensor)]
    assert len(ours) == 1 and ours[0]._addr == HEATER, built
    assert ours[0].is_on is True
    assert ours[0].unique_id.endswith("_0404_no_heat_source")
    coordinator.report("EnergySrc", "GasLevel", 1, HEATER)
    assert ours[0].is_on is False


if __name__ == "__main__":
    stubs.run_tests(globals(), "no heat source")

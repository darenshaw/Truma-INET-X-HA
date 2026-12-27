#!/usr/bin/env python3
"""The heat source presets of the climate entity.

An Alde's gas and electric element are two controls, and heating depends on
at least one being on. The presets put both into one choice on the thermostat.

What it pins, against the real climate module:

1. an Alde offers gas, each electric step it lists, and gas with each step,
2. the preset is read back from the two parameters, whoever changed them, and
   both off is "Off",
3. the source being kept is written before the other is switched off, so a
   running heater never has neither,
4. choosing one writes nothing but the two sources,
5. presets are offered in every mode, off included,
6. a Combi offers none: it keeps gas and electric as separate entities.

Run: ``python3 tests/test_climate_presets.py``
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stubs  # noqa: E402

ALDE = 0x0404
COMBI = 0x0201
PANEL = 0x0101

stubs.install_homeassistant()
BUS = stubs.load("bus")
stubs.load("const")
stubs.mod("truma_pkg.coordinator", TrumaCoordinator=object, TrumaConfigEntry=object)
stubs.load("profiles")
stubs.load("entity")
CLIMATE = stubs.load("climate")

GAS = "GasLevel"
ELECTRIC = "ElectricLevel"
PRESET = stubs.ClimateEntityFeature.PRESET_MODE


def _alde(steps: int = 3, gas: bool = True):
    coordinator = stubs.FakeCoordinator(BUS.Bus())
    coordinator.report("Identify", "Supplier", "Alde", ALDE)
    coordinator.report("RoomClimate", "Mode", 3, PANEL)
    coordinator.describe(
        "EnergySrc", ELECTRIC, ALDE, type=2, avail=1, v=0,
        enum=[{"v": v, "n": f"{v}kW", "a": 1} for v in range(steps + 1)],
    )
    if gas:
        coordinator.describe(
            "EnergySrc", GAS, ALDE, type=2, avail=1, v=0,
            enum=[{"v": 0, "n": "Gas off", "a": 1}, {"v": 1, "n": "Gas on", "a": 1}],
        )
    return coordinator, CLIMATE.TrumaClimate(coordinator, ALDE)


def _choose(coordinator, entity, preset: str) -> list[tuple[str, int]]:
    coordinator.writes.clear()
    asyncio.run(entity.async_set_preset_mode(preset))
    assert all(w[:2] == (ALDE, "EnergySrc") for w in coordinator.writes)
    return [w[2:] for w in coordinator.writes]


def test_an_alde_offers_gas_electric_and_both() -> None:
    _, entity = _alde()
    assert entity.preset_modes == [
        "Gas",
        "Electric 1 kW", "Electric 2 kW", "Electric 3 kW",
        "Gas + electric 1 kW", "Gas + electric 2 kW", "Gas + electric 3 kW",
        "Off",
    ], entity.preset_modes


def test_only_the_steps_the_heater_lists_are_offered() -> None:
    _, entity = _alde(steps=2)
    assert not [p for p in entity.preset_modes if "3 kW" in p], entity.preset_modes


def test_the_preset_follows_the_two_sources() -> None:
    coordinator, entity = _alde()
    for gas, electric, preset in (
        (0, 0, "Off"),
        (1, 0, "Gas"),
        (0, 2, "Electric 2 kW"),
        (1, 3, "Gas + electric 3 kW"),
    ):
        coordinator.report("EnergySrc", GAS, gas, ALDE)
        coordinator.report("EnergySrc", ELECTRIC, electric, ALDE)
        assert entity.preset_mode == preset, (gas, electric, entity.preset_mode)


def test_the_kept_source_is_written_before_the_other_goes_off() -> None:
    coordinator, entity = _alde()
    assert _choose(coordinator, entity, "Gas") == [(GAS, 1), (ELECTRIC, 0)]
    assert _choose(coordinator, entity, "Electric 3 kW") == [(ELECTRIC, 3), (GAS, 0)]
    assert _choose(coordinator, entity, "Gas + electric 1 kW") == [
        (GAS, 1), (ELECTRIC, 1),
    ]


def test_off_switches_both_off() -> None:
    coordinator, entity = _alde()
    assert _choose(coordinator, entity, "Off") == [(ELECTRIC, 0), (GAS, 0)]


def test_every_preset_reads_back_as_itself() -> None:
    coordinator, entity = _alde()
    for preset in entity.preset_modes:
        for param, value in _choose(coordinator, entity, preset):
            coordinator.report("EnergySrc", param, value, ALDE)
        assert entity.preset_mode == preset


def test_presets_are_offered_in_every_mode() -> None:
    coordinator, entity = _alde()
    for mode in (0, 3, 5):
        coordinator.report("RoomClimate", "Mode", mode, PANEL)
        assert entity.supported_features & PRESET, mode


def test_an_alde_without_gas_offers_and_writes_electric_alone() -> None:
    coordinator, entity = _alde(gas=False)
    assert entity.preset_modes == ["Electric 1 kW", "Electric 2 kW", "Electric 3 kW", "Off"]
    assert _choose(coordinator, entity, "Electric 1 kW") == [(ELECTRIC, 1)]
    coordinator.report("EnergySrc", ELECTRIC, 1, ALDE)
    assert entity.preset_mode == "Electric 1 kW"
    assert _choose(coordinator, entity, "Off") == [(ELECTRIC, 0)]


def test_a_combi_offers_none() -> None:
    coordinator = stubs.FakeCoordinator(BUS.Bus())
    coordinator.report("Identify", "Supplier", "Truma", COMBI)
    coordinator.report("EnergySrc", GAS, 1, COMBI)
    coordinator.report("EnergySrc", ELECTRIC, 1, COMBI)
    entity = CLIMATE.TrumaClimate(coordinator, COMBI)
    assert entity.preset_modes is None
    assert entity.preset_mode is None
    assert not entity.supported_features & PRESET


if __name__ == "__main__":
    stubs.run_tests(globals(), "climate presets")

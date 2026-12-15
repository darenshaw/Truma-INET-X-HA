#!/usr/bin/env python3
"""Offline checks for the panel's six timer switches.

Measured on the van (2026-09-16), with one timer configured in the first slot
and nothing in the other five::

    TimerConfig.Timer1      {"id": 1, "name": "23 °C", "symbol": 1,
                             "start": "06:30", "end": "",
                             "wd": [1, 1, 1, 1, 1, 1, 1]}   type 206 perm 0
    TimerConfig.Timer1State 1                               type 119 avail 1
    TimerConfig.Timer2..6   the same shape, all zeros,      type 206 avail 0

What it pins:

1. a panel publishes all six slots always, and only the filled ones become
   switches -- an empty slot is not a timer that is off, it is not a timer,
2. a slot filled after startup gets its switch at that update, without a
   restart,
3. the switch arms and disarms its own slot,
4. each switch is named by its slot number,
5. the timer itself stays read-only; only its on/off flag is written,
6. the switch is named and iconed.

Run: ``python3 tests/test_timer_entities.py``
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stubs  # noqa: E402

SRC = stubs.SRC

PANEL = 0x0101

stubs.install_homeassistant()
BUS = stubs.load("bus")
stubs.load("const")
stubs.mod("truma_pkg.coordinator", TrumaCoordinator=object, TrumaConfigEntry=object)
PROFILES = stubs.load("profiles")
stubs.load("entity")
SWITCH = stubs.load("switch")
SENSOR = stubs.load("sensor")

# The van's own timer, as the panel published it.
MORNING = {
    "id": 1,
    "name": "23 °C",
    "symbol": 1,
    "start": "06:30",
    "end": "",
    "wd": [1, 1, 1, 1, 1, 1, 1],
}
# What an empty slot carries. Note that it is not blank: it is a whole
# structure of zeros, which is why the avail flag is the thing to read.
EMPTY = {
    "id": 0,
    "name": "DefaultTimer",
    "symbol": 7,
    "start": "00:00",
    "end": "00:00",
    "wd": [0, 0, 0, 0, 0, 0, 0],
}


def _coordinator() -> stubs.FakeCoordinator:
    return stubs.FakeCoordinator(BUS.Bus())


def _by_param(entities, param: str):
    for entity in entities:
        if getattr(entity, "_param", None) == param:
            return entity
    raise AssertionError(f"no entity for {param}")


def _publish_panel(coordinator, filled: int = 1) -> None:
    """Publish all six slots, the first ``filled`` of them with a timer."""
    for slot in range(1, 7):
        armed = slot <= filled
        coordinator.describe(
            "TimerConfig",
            f"Timer{slot}",
            PANEL,
            type=206,
            perm=0,
            avail=1 if armed else 0,
            v=MORNING if armed else EMPTY,
        )
        coordinator.describe(
            "TimerConfig",
            f"Timer{slot}State",
            PANEL,
            type=119,
            avail=1 if armed else 0,
            v=1 if armed else 0,
        )


def test_an_empty_slot_is_not_a_timer() -> None:
    coordinator = _coordinator()
    switches = stubs.setup_platform(SWITCH, coordinator)
    _publish_panel(coordinator)

    timers = [e for e in switches if e._topic == "TimerConfig"]
    assert [e._param for e in timers] == ["Timer1State"], (
        "five empty slots were offered as switches that arm nothing"
    )


def test_a_slot_filled_later_appears_without_a_restart() -> None:
    coordinator = _coordinator()
    switches = stubs.setup_platform(SWITCH, coordinator)
    _publish_panel(coordinator)

    # A second timer put in at the panel: the slot stops being unavailable and
    # starts carrying something.
    _publish_panel(coordinator, filled=2)

    assert [e._param for e in switches if e._topic == "TimerConfig"] == [
        "Timer1State",
        "Timer2State",
    ]


def test_the_switch_arms_its_own_slot() -> None:
    coordinator = _coordinator()
    switches = stubs.setup_platform(SWITCH, coordinator)
    _publish_panel(coordinator, filled=3)

    third = _by_param(switches, "Timer3State")
    assert third.is_on is True
    asyncio.run(third.async_turn_off())
    assert coordinator.writes == [(PANEL, "TimerConfig", "Timer3State", 0)]

    coordinator.report("TimerConfig", "Timer3State", 0, PANEL)
    assert third.is_on is False
    asyncio.run(third.async_turn_on())
    assert coordinator.writes[-1] == (PANEL, "TimerConfig", "Timer3State", 1)


def test_each_switch_is_named_by_its_slot() -> None:
    coordinator = _coordinator()
    switches = stubs.setup_platform(SWITCH, coordinator)
    _publish_panel(coordinator, filled=6)

    for slot in range(1, 7):
        arm = _by_param(switches, f"Timer{slot}State")
        assert arm._attr_translation_placeholders == {"slot": str(slot)}
        # One translation key for all six, because they are one entity six
        # times over and the slot number is a placeholder in its name. What
        # tells the six apart is the parameter, which is what identifies them.
        assert arm._attr_translation_key == "timer"
        assert arm.unique_id.endswith(f"TimerConfig.Timer{slot}State_switch")


def test_the_panel_calls_the_timer_itself_read_only() -> None:
    # Which is why nothing here writes a timer's times, days or name: the
    # panel describes the structure with perm 0, the way it describes its
    # serial number and its clock, and a write is refused before it is sent.
    coordinator = _coordinator()
    _publish_panel(coordinator)

    ok, why = coordinator.data.validate_write(PANEL, "TimerConfig", "Timer1", 1)
    assert ok is False
    assert "read-only" in why

    # The flag beside it carries no perm at all, and is written.
    ok, _ = coordinator.data.validate_write(PANEL, "TimerConfig", "Timer1State", 0)
    assert ok is True


def test_every_timer_key_is_named_and_iconed() -> None:
    strings = json.loads((SRC / "strings.json").read_text())["entity"]
    icons = json.loads((SRC / "icons.json").read_text())["entity"]
    keys = {("switch", "timer")}
    for platform, key in keys:
        assert key in strings[platform], f"{key} has no name"
        assert key in icons[platform], f"{key} has no icon"

    # The slot number is interpolated into the name, so the placeholder has to
    # be in the string the entity is named from.
    assert "{slot}" in strings["switch"]["timer"]["name"]

    for path in sorted((SRC / "translations").glob("*.json")):
        entity = json.loads(path.read_text())["entity"]
        for platform, key in keys:
            assert key in entity[platform], f"{path.name} is missing {key}"
        assert "{slot}" in entity["switch"]["timer"]["name"], path.name


def test_each_filled_slot_shows_its_schedule() -> None:
    """The timer is read-only over BLE, so it is shown, not edited."""
    coordinator = _coordinator()
    sensors = stubs.setup_platform(SENSOR, coordinator)
    _publish_panel(coordinator)

    schedules = [e for e in sensors if e._topic == "TimerConfig"]
    assert [e._param for e in schedules] == ["Timer1"], (
        "an empty slot was offered as a schedule"
    )
    schedule = schedules[0]
    assert schedule.native_value == "23 °C: 06:30, daily"
    assert schedule.extra_state_attributes == {
        "timer_name": "23 °C",
        "start": "06:30",
        "end": None,
        "days": "daily",
    }
    assert schedule._attr_translation_placeholders == {"slot": "1"}


def test_a_schedule_names_its_days_and_its_end() -> None:
    weekdays = dict(MORNING, start="07:00", end="07:30", wd=[1, 1, 1, 1, 1, 0, 0])
    assert (
        PROFILES._timer_schedule(weekdays)
        == "23 °C: 07:00-07:30, Mon Tue Wed Thu Fri"
    )
    weekend = dict(MORNING, name="", wd=[0, 0, 0, 0, 0, 1, 1])
    assert PROFILES._timer_schedule(weekend) == "06:30, Sat Sun"
    # What an empty slot carries reads as nothing rather than "00:00-00:00".
    assert PROFILES._timer_schedule(EMPTY) is None
    assert PROFILES._timer_schedule(None) is None


def test_the_active_timer_count_is_a_sensor() -> None:
    coordinator = _coordinator()
    sensors = stubs.setup_platform(SENSOR, coordinator)
    coordinator.report("TimerConfig", "TimerEnableCount", 2, PANEL)

    count = _by_param(sensors, "TimerEnableCount")
    assert count.native_value == 2
    assert count.row.translation_key == "active_timers"


def test_the_panel_timers_sit_on_their_own_device() -> None:
    """Switches, schedules and the count on "Timers (iNet X)", not the panel.

    Only the device moves: the unique_id still names the panel's address,
    which is what keeps each entity's id and history where they were.
    """
    coordinator = _coordinator()
    switches = stubs.setup_platform(SWITCH, coordinator)
    sensors = stubs.setup_platform(SENSOR, coordinator)
    _publish_panel(coordinator)
    coordinator.report("TimerConfig", "TimerEnableCount", 1, PANEL)
    coordinator.report("PowerMgmt", "PwrMode", 3, PANEL)

    timer_device = coordinator.panel_timers_device_info()
    timers = [e for e in switches + sensors if e._topic == "TimerConfig"]
    assert len(timers) == 3, [e._param for e in timers]
    for entity in timers:
        assert entity._attr_device_info == timer_device, entity._param
        assert entity._attr_unique_id.startswith(
            f"{coordinator.unique_id}_{PANEL:04X}_TimerConfig."
        ), entity._attr_unique_id

    # Everything else of the panel's stays on the panel.
    other = _by_param(sensors, "PwrMode")
    assert other._attr_device_info == coordinator.device_info(PANEL)


def test_the_schedule_and_count_are_named_and_iconed() -> None:
    for name in ("strings.json", "translations/en.json", "translations/de.json"):
        sensors = json.loads((SRC / name).read_text())["entity"]["sensor"]
        assert "{slot}" in sensors["timer_schedule"]["name"], name
        assert sensors["active_timers"]["name"], name
    icons = json.loads((SRC / "icons.json").read_text())["entity"]["sensor"]
    assert "timer_schedule" in icons
    assert "active_timers" in icons


stubs.run_tests(globals(), "timer entities")

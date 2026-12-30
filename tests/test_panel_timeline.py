#!/usr/bin/env python3
"""Offline checks for the record of what changed on the panel.

What it pins:

1. nothing is recorded before the bus is connected and discovered, and a change
   counts only once two looks agree, so a half-arrived version is never written,
2. a panel update is recorded as it was measured on 3.5.38.1 -> 3.6.18.1: the
   version, the error catalogue and the one new value,
3. a restart, a drop or a look that lacks something records nothing again,
4. a fault is recorded when it comes and when it goes,
5. the clock offset follows summer time and ignores the minute between frames,
6. the record is capped with the first look kept, and holds no serial number,
   address or phone name,
7. a record that goes wrong raises nothing.

Run: ``python3 tests/test_panel_timeline.py``
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stubs  # noqa: E402

stubs.install_homeassistant()
BUS = stubs.load("bus")
stubs.load("const")

PANEL, HEATER, PHONE = 0x0101, 0x0404, 0x0500


class _Store:
    saved: dict | None = None

    def __init__(self, *_a) -> None:
        pass

    async def async_load(self):
        return json.loads(json.dumps(type(self).saved)) if type(self).saved else None

    def async_delay_save(self, data, _delay) -> None:
        type(self).saved = json.loads(json.dumps(data()))


stubs.mod("homeassistant.helpers.storage", Store=_Store)
stubs.mod("homeassistant.helpers.event", async_track_time_interval=lambda *_a: lambda: None)
TL = stubs.load("panel_timeline")


class _Coordinator:
    def __init__(self, bus) -> None:
        self.data = bus
        self.listeners: list = []

    def async_add_listener(self, listener):
        self.listeners.append(listener)
        return lambda: self.listeners.remove(listener)


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 30, 20, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        self.now += timedelta(minutes=1)
        return self.now


def _software(bus, addr, *parts) -> None:
    for name, part in zip(("SwMaj", "SwMin", "SwBgFx", "SwBdNr"), parts):
        bus.update("Identify", name, part, addr)


def _bus():
    bus = BUS.Bus()
    bus.connected = bus.discovered = True
    _software(bus, PANEL, 3, 5, 38, 1)
    for part, value in (("Maj", 3), ("Min", 4), ("BgFx", 27)):
        bus.update("Install", f"SwPrevious{part}", value, PANEL)
    bus.update("Identify", "Name", "iNet X Panel", PANEL)
    bus.update("Identify", "SerialNr", "IPBMTEU-A-00000001", PANEL)
    bus.update("Panel", "ErrCatVer", "2026.5.27.95637", PANEL)
    bus.update("TimeAndDate", "SystemTime", 1798659660, PANEL)
    bus.update("Identify", "Name", "Alde Compact 3020 HE", HEATER)
    bus.update("ErrorReset", "ErrCode", [], HEATER)
    bus.update("MobileIdentity", "UserName", "Darens iPhone", PHONE)
    return bus


def _timeline(bus, fresh=True):
    if fresh:
        _Store.saved = None
    line = TL.PanelTimeline(None, "e", _Coordinator(bus), clock=_Clock())
    asyncio.run(line.async_start())
    return line


def _look(line) -> list[str]:
    before = len(line.events)
    line.check()
    line.check()
    return [event["event"] for event in line.events[before:]]


def _update_panel(bus) -> None:
    _software(bus, PANEL, 3, 6, 18, 1)
    bus.update("Install", "SwPreviousMin", 5, PANEL)
    bus.update("Install", "SwPreviousBgFx", 38, PANEL)
    bus.update("Panel", "ErrCatVer", "2026.12.2.104604", PANEL)
    bus.update("TimeAndDate", "LocalTime", 1798659660, PANEL)


def test_the_first_look_waits_for_the_whole_bus() -> None:
    bus = _bus()
    bus.discovered = False
    line = _timeline(bus)
    assert _look(line) == []
    bus.discovered = True
    line.check()
    assert line.events == [], "one look is not enough"
    line.check()
    first = line.events[0]
    assert first["event"] == TL.FIRST_SEEN
    assert first["software"]["0x0101"] == "3.5.38.1"
    assert first["panel_updated_from"] == "3.4.27"
    assert first["clock_offset_min"] is None, "3.5 sends no local time"
    assert _look(line) == []


def test_a_panel_update_is_recorded_as_it_happened() -> None:
    bus = _bus()
    line = _timeline(bus)
    _look(line)
    # Half of the version has arrived: no version like that ever ran.
    bus.update("Identify", "SwMin", 6, PANEL)
    line.check()
    _update_panel(bus)
    assert _look(line) == [
        TL.SOFTWARE_CHANGED, TL.CATALOGUE_CHANGED, TL.CLOCK_OFFSET_CHANGED, TL.VALUES_ADDED,
    ]
    software, catalogue, offset, values = line.events[-4:]
    assert (software["from"], software["to"]) == ("3.5.38.1", "3.6.18.1")
    assert software["panel_updated_from"] == "3.5.38"
    assert catalogue["to"] == "2026.12.2.104604"
    assert (offset["from"], offset["to"]) == (None, 0)
    assert values["values"] == ["0x0101 TimeAndDate.LocalTime"]
    assert _look(line) == []


def test_a_restart_and_a_drop_record_nothing_again() -> None:
    bus = _bus()
    _look(_timeline(bus))
    again = _timeline(bus, fresh=False)
    assert _look(again) == [] and len(again.events) == 1
    bus.connected = False
    _update_panel(bus)
    assert _look(again) == [], "an offline bus is only what it last said"
    bus.connected = True
    assert TL.SOFTWARE_CHANGED in _look(again), "updated while it was away"
    # A heater that has not answered yet, and then has.
    heater = bus.devices.pop(HEATER)
    assert _look(again) == []
    bus.devices[HEATER] = heater
    assert _look(again) == []


def test_faults_come_and_go() -> None:
    bus = _bus()
    line = _timeline(bus)
    _look(line)
    bus.update("ErrorReset", "ErrCode", [{"sev": 1, "code": 412, "resettable": 0}], HEATER)
    line._coordinator.listeners[0]()
    line._coordinator.listeners[0]()
    bus.update("ErrorReset", "ErrCode", [], HEATER)
    line._coordinator.listeners[0]()
    assert [(e["event"], e["device"], e["code"]) for e in line.events[1:]] == [
        (TL.FAULT_RAISED, "0x0404", 412), (TL.FAULT_CLEARED, "0x0404", 412),
    ]


def test_the_clock_offset_follows_summer_time() -> None:
    bus = _bus()
    bus.update("TimeAndDate", "LocalTime", 1798659720, PANEL)  # a minute between frames
    line = _timeline(bus)
    _look(line)
    assert line.events[0]["clock_offset_min"] == 0
    bus.update("TimeAndDate", "LocalTime", 1798659660 + 3600, PANEL)
    assert _look(line) == [TL.CLOCK_OFFSET_CHANGED]
    assert line.events[-1]["to"] == 60


def test_the_record_is_capped_and_names_nobody() -> None:
    bus = _bus()
    line = _timeline(bus)
    _look(line)
    for build in range(2, 80):
        bus.update("Identify", "SwBdNr", build, PANEL)
        _look(line)
    assert len(line.events) == TL.EVENTS_KEPT
    assert line.events[0]["event"] == TL.FIRST_SEEN
    text = json.dumps([line.as_dict(), _Store.saved])
    for private in ("IPBMTEU", "iPhone", "0x0500"):
        assert private not in text, private


def test_nothing_ever_raises() -> None:
    line = _timeline(_bus())
    line._coordinator.data = object()
    line.check()
    line.note_faults()
    line._coordinator.data = None
    line.check()
    line.note_faults()
    assert line.events == []


if __name__ == "__main__":
    stubs.run_tests(globals(), "panel timeline")

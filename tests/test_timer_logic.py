#!/usr/bin/env python3
"""Offline checks for the Home Assistant timers' rules (``timer_logic.py``).

No Home Assistant: the module is plain Python. What it pins:

1. heating against water is never an overlap; heating against heating, water
   against water and "both" against either are,
2. overlaps are found across midnight and across Sunday into Monday,
3. a timer starts once at its start, and at its end switches off only what it
   still owns -- a later start takes a shared function over,
4. a timer ending at the minute another starts does not switch off what the
   new one has just taken,
5. after a restart the timers inside their period are owned, so their end
   still switches off, and nothing is started,
6. the card's input is checked: names, times, days, temperatures, and gas and
   electric both off.

Run: ``python3 tests/test_timer_logic.py``
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "custom_components" / "truma_inetx" / "timer_logic.py"
spec = importlib.util.spec_from_file_location("timer_logic", SRC)
logic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(logic)

ALL = [True] * 7
MON = 0
SUN = 6


def t(id_, mode, start, end, days=ALL, **kw):
    return logic.normalise(
        {
            "id": id_, "name": id_, "mode": mode, "start": start, "end": end,
            "days": list(days), "temperature": kw.get("temperature", 21),
            "priority": kw.get("priority", "Electric"),
            "electric": kw.get("electric", "2 kW"), "gas": kw.get("gas", True),
            "enabled": kw.get("enabled", True),
        }
    )


def m(hhmm):
    return logic.parse_hhmm(hhmm)


def test_heating_and_water_do_not_clash():
    assert not logic.overlaps(t("a", "heating", "06:00", "08:00"), t("b", "water", "07:00", "09:00"))
    assert logic.overlaps(t("a", "heating", "06:00", "08:00"), t("b", "heating", "07:00", "09:00"))
    assert logic.overlaps(t("a", "water", "06:00", "08:00"), t("b", "water", "07:00", "09:00"))
    assert logic.overlaps(t("a", "both", "06:00", "08:00"), t("b", "water", "07:00", "09:00"))
    assert logic.overlaps(t("a", "heating", "06:00", "08:00"), t("b", "both", "07:00", "09:00"))


def test_back_to_back_is_not_an_overlap():
    assert not logic.overlaps(t("a", "heating", "06:00", "08:00"), t("b", "heating", "08:00", "09:00"))


def test_days_matter():
    mon = [True] + [False] * 6
    tue = [False, True] + [False] * 5
    assert not logic.overlaps(t("a", "heating", "06:00", "08:00", mon), t("b", "heating", "06:00", "08:00", tue))


def test_midnight_and_week_wrap():
    sun = [False] * 6 + [True]
    mon = [True] + [False] * 6
    # Sunday 22:00 to Monday 06:00 against Monday 05:00-07:00.
    assert logic.overlaps(t("a", "heating", "22:00", "06:00", sun), t("b", "heating", "05:00", "07:00", mon))
    assert not logic.overlaps(t("a", "heating", "22:00", "06:00", sun), t("b", "heating", "06:00", "07:00", mon))


def test_start_once_end_switches_off():
    timers = [t("a", "both", "06:30", "08:00")]
    start, stop, owners = logic.plan_minute(timers, {}, MON, m("06:30"))
    assert start == ["a"] and stop == {} and owners == {"heating": "a", "water": "a"}
    start, stop, owners = logic.plan_minute(timers, owners, MON, m("07:00"))
    assert start == [] and stop == {}, "nothing is re-sent mid-run"
    start, stop, owners = logic.plan_minute(timers, owners, MON, m("08:00"))
    assert start == [] and stop == {"a": ["heating", "water"]} and owners == {}


def test_later_start_takes_over():
    timers = [t("a", "heating", "06:00", "09:00"), t("b", "heating", "07:00", "08:00")]
    _, _, owners = logic.plan_minute(timers, {}, MON, m("06:00"))
    _, _, owners = logic.plan_minute(timers, owners, MON, m("07:00"))
    assert owners == {"heating": "b"}
    _, stop, owners = logic.plan_minute(timers, owners, MON, m("08:00"))
    assert stop == {"b": ["heating"]}
    _, stop, owners = logic.plan_minute(timers, owners, MON, m("09:00"))
    assert stop == {}, "a no longer owns heating, so its end leaves it alone"


def test_water_timer_does_not_switch_off_heating():
    timers = [t("a", "heating", "06:00", "09:00"), t("b", "water", "07:00", "08:00")]
    _, _, owners = logic.plan_minute(timers, {}, MON, m("06:00"))
    _, _, owners = logic.plan_minute(timers, owners, MON, m("07:00"))
    _, stop, owners = logic.plan_minute(timers, owners, MON, m("08:00"))
    assert stop == {"b": ["water"]} and owners == {"heating": "a"}


def test_handover_at_the_same_minute():
    timers = [t("a", "heating", "06:00", "08:00"), t("b", "heating", "08:00", "09:00")]
    _, _, owners = logic.plan_minute(timers, {}, MON, m("06:00"))
    start, stop, owners = logic.plan_minute(timers, owners, MON, m("08:00"))
    assert start == ["b"] and stop == {} and owners == {"heating": "b"}


def test_disabled_does_not_start():
    timers = [t("a", "heating", "06:00", "08:00", enabled=False)]
    start, _, _ = logic.plan_minute(timers, {}, MON, m("06:00"))
    assert start == []


def test_wrong_day_does_not_start():
    timers = [t("a", "heating", "06:00", "08:00", [False] * 6 + [True])]
    assert logic.plan_minute(timers, {}, MON, m("06:00"))[0] == []
    assert logic.plan_minute(timers, {}, SUN, m("06:00"))[0] == ["a"]


def test_restart_mid_run():
    timers = [t("a", "heating", "22:00", "06:00", [False] * 6 + [True]), t("b", "water", "07:00", "08:00")]
    # Monday 03:00: a began Sunday 22:00 and is still running.
    assert logic.owners_at(timers, MON, m("03:00")) == {"heating": "a"}
    assert logic.owners_at(timers, MON, m("07:30")) == {"water": "b"}
    assert logic.owners_at(timers, MON, m("12:00")) == {}


def test_restart_latest_start_wins():
    timers = [t("a", "heating", "06:00", "09:00"), t("b", "heating", "07:00", "08:00")]
    assert logic.owners_at(timers, MON, m("07:30")) == {"heating": "b"}


def test_conflicts_list():
    a = t("a", "heating", "06:00", "08:00")
    clashes = logic.conflicts(t("b", "both", "07:00", "09:00"), [a])
    assert [c["id"] for c in clashes] == ["a"]
    assert logic.conflicts(a, [a]) == [], "a timer never clashes with itself"


def test_validation():
    def bad(**changes):
        raw = {"name": "x", "mode": "heating", "start": "06:00", "end": "08:00",
               "days": ALL, "temperature": 21, "priority": "Gas", "electric": "1 kW", "gas": True}
        raw.update(changes)
        try:
            logic.normalise(raw)
        except logic.TimerError as err:
            return str(err)
        return None

    assert bad() is None
    assert bad(name="  ")
    assert bad(start="25:00")
    assert bad(end="06:00")
    assert bad(days=[False] * 7)
    assert bad(temperature=40)
    assert bad(temperature=None)
    assert bad(mode="water", temperature=None) is None, "water needs no temperature"
    assert bad(gas=False, electric="off")
    assert bad(priority="Diesel")


def test_temperature_rounds_to_half():
    assert t("a", "heating", "06:00", "08:00", temperature=21.3)["temperature"] == 21.5


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for test in tests:
        test()
    print(f"OK: {len(tests)} timer logic checks")

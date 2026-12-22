"""Home Assistant timers for the Alde: the rules, with no Home Assistant in them.

The panel's own timers are read-only over BLE (``perm`` 0, see profiles.py), so
these timers live in Home Assistant instead and drive the same entities a
person would. Everything here is plain Python so the rules can be checked
offline -- what a timer is, when it starts, what it overlaps -- and
``timers.py`` is the thin glue that stores them and calls the services.

The rules, as agreed for the Alde:

* A timer runs heating, hot water or both, from a start time to an end time,
  on the days ticked. An end earlier than the start runs past midnight.
* At the start it sends its settings **once**. It never re-sends them during
  the period, so the Alde's load monitor dropping the element from 3 kW to
  1 kW, or a change made by hand, is left alone.
* At the end it switches off only what it still owns. Two timers over the same
  function overlap; the later start takes that function over, and the earlier
  one's end then leaves it alone. Heating against water is no overlap.
* After a restart nothing is re-sent: timers already inside their period are
  taken as running, so their end still switches off.
"""

from __future__ import annotations

import uuid
from typing import Any

MAX_TIMERS = 10
MINUTES_PER_DAY = 24 * 60
MINUTES_PER_WEEK = 7 * MINUTES_PER_DAY

HEATING = "heating"
WATER = "water"
BOTH = "both"
FUNCTIONS: dict[str, frozenset[str]] = {
    HEATING: frozenset({HEATING}),
    WATER: frozenset({WATER}),
    BOTH: frozenset({HEATING, WATER}),
}

PRIORITIES = ("Electric", "Gas")
ELECTRIC_LEVELS = ("off", "1 kW", "2 kW", "3 kW")
TEMP_MIN = 5.0
TEMP_MAX = 30.0
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class TimerError(ValueError):
    """A timer that cannot be saved, with a message fit for the card."""


def parse_hhmm(value: Any) -> int:
    """Minutes past midnight from ``"HH:MM"``."""
    if not isinstance(value, str):
        raise TimerError("Times must look like 07:30")
    hours, sep, minutes = value.strip().partition(":")
    if not sep or not hours.isdigit() or not minutes.isdigit():
        raise TimerError("Times must look like 07:30")
    h, m = int(hours), int(minutes)
    if not (0 <= h < 24 and 0 <= m < 60):
        raise TimerError("Times must be between 00:00 and 23:59")
    return h * 60 + m


def fmt_hhmm(minutes: int) -> str:
    """``"HH:MM"`` from minutes past midnight."""
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def normalise(
    raw: dict[str, Any],
    *,
    priorities: tuple[str, ...] | list[str] = PRIORITIES,
    electric_levels: tuple[str, ...] | list[str] = ELECTRIC_LEVELS,
    temp_min: float = TEMP_MIN,
    temp_max: float = TEMP_MAX,
) -> dict[str, Any]:
    """A clean timer from what the card sent, or ``TimerError``."""
    name = str(raw.get("name") or "").strip()
    if not name:
        raise TimerError("Give the timer a name")
    if len(name) > 40:
        raise TimerError("Keep the name to 40 characters")

    start = parse_hhmm(raw.get("start"))
    end = parse_hhmm(raw.get("end"))
    if start == end:
        raise TimerError("Start and end can't be the same time")

    mode = raw.get("mode")
    if mode not in FUNCTIONS:
        raise TimerError("Choose heating, water or both")

    days = raw.get("days")
    if (
        not isinstance(days, list)
        or len(days) != 7
        or not all(isinstance(d, bool) for d in days)
    ):
        raise TimerError("Days must be seven on/off flags, Monday first")
    if not any(days):
        raise TimerError("Tick at least one day")

    priority = raw.get("priority")
    if priority not in priorities:
        raise TimerError(f"Priority must be one of: {', '.join(priorities)}")
    electric = raw.get("electric")
    if electric not in electric_levels:
        raise TimerError(f"Electric must be one of: {', '.join(electric_levels)}")
    gas = raw.get("gas", True)
    # None is a timer that leaves gas as it finds it: one saved while the
    # vehicle had no gas switch, so nobody has said what gas should do.
    if gas is not None and not isinstance(gas, bool):
        raise TimerError("Gas must be on or off")
    if gas is False and electric == electric_levels[0]:
        raise TimerError("With gas off and electric off nothing can heat")

    temperature: float | None = None
    if HEATING in FUNCTIONS[mode]:
        try:
            temperature = round(float(raw.get("temperature")) * 2) / 2
        except (TypeError, ValueError):
            raise TimerError("Set a temperature for heating") from None
        if not (temp_min <= temperature <= temp_max):
            raise TimerError(
                f"Temperature must be {temp_min:g}–{temp_max:g} °C"
            )

    timer_id = raw.get("id")
    if not isinstance(timer_id, str) or not timer_id:
        timer_id = uuid.uuid4().hex[:12]

    return {
        "id": timer_id,
        "name": name,
        "enabled": bool(raw.get("enabled", True)),
        "start": fmt_hhmm(start),
        "end": fmt_hhmm(end),
        "days": list(days),
        "mode": mode,
        "temperature": temperature,
        "priority": priority,
        "electric": electric,
        "gas": gas,
    }


def duration(timer: dict[str, Any]) -> int:
    """How long one run lasts, in minutes, across midnight if need be."""
    start = parse_hhmm(timer["start"])
    end = parse_hhmm(timer["end"])
    return (end - start) % MINUTES_PER_DAY


def runs(timer: dict[str, Any]) -> list[tuple[int, int]]:
    """Each run in the week as (start, end) minutes from Monday 00:00.

    An end can pass the end of the week; ``overlaps`` wraps for it.
    """
    start = parse_hhmm(timer["start"])
    length = duration(timer)
    return [
        (day * MINUTES_PER_DAY + start, day * MINUTES_PER_DAY + start + length)
        for day, ticked in enumerate(timer["days"])
        if ticked
    ]


def shares_function(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Whether the two could fight: heating against water never does."""
    return bool(FUNCTIONS[a["mode"]] & FUNCTIONS[b["mode"]])


def overlaps(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Whether two timers fight over a function at any point in the week."""
    if not shares_function(a, b):
        return False
    for a_start, a_end in runs(a):
        for b_start, b_end in runs(b):
            for shift in (-MINUTES_PER_WEEK, 0, MINUTES_PER_WEEK):
                if a_start < b_end + shift and b_start + shift < a_end:
                    return True
    return False


def conflicts(timer: dict[str, Any], others: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The other timers this one would overlap, for the card to warn about."""
    return [
        {
            "id": other["id"],
            "name": other["name"],
            "mode": other["mode"],
            "start": other["start"],
            "end": other["end"],
        }
        for other in others
        if other["id"] != timer["id"] and overlaps(timer, other)
    ]


def minute_of_week(weekday: int, minute: int) -> int:
    """Minutes from Monday 00:00; ``weekday`` is Python's, Monday 0."""
    return weekday * MINUTES_PER_DAY + minute


def starts_at(timer: dict[str, Any], weekday: int, minute: int) -> bool:
    """Whether the timer starts at this minute on this day."""
    return (
        timer["enabled"]
        and timer["days"][weekday]
        and parse_hhmm(timer["start"]) == minute
    )


def run_started(timer: dict[str, Any], weekday: int, minute: int) -> int | None:
    """When the run covering this minute began, in minutes of the week.

    ``None`` when the timer is off or not inside a run. Used after a restart
    and to decide who took a function over last.
    """
    if not timer["enabled"]:
        return None
    now = minute_of_week(weekday, minute)
    for start, end in runs(timer):
        for shift in (-MINUTES_PER_WEEK, 0):
            if start + shift <= now < end + shift:
                return start + shift
    return None


def owners_at(timers: list[dict[str, Any]], weekday: int, minute: int) -> dict[str, str]:
    """Which timer owns each function now: the latest start wins."""
    best: dict[str, tuple[int, str]] = {}
    for timer in timers:
        began = run_started(timer, weekday, minute)
        if began is None:
            continue
        for function in FUNCTIONS[timer["mode"]]:
            if function not in best or began >= best[function][0]:
                best[function] = (began, timer["id"])
    return {function: timer_id for function, (_, timer_id) in best.items()}


def plan_minute(
    timers: list[dict[str, Any]],
    owners: dict[str, str],
    weekday: int,
    minute: int,
) -> tuple[list[str], dict[str, list[str]], dict[str, str]]:
    """What to do this minute.

    Returns ``(to_start, to_stop, owners)``: the timers to start, in order;
    for each timer ending, the functions it still owns and so switches off;
    and the owners afterwards. Ends are worked out before starts, so a timer
    that ends at 08:00 does not switch off what one starting at 08:00 has
    just taken.
    """
    owners = dict(owners)
    by_id = {t["id"]: t for t in timers}
    to_stop: dict[str, list[str]] = {}
    for function, timer_id in list(owners.items()):
        timer = by_id.get(timer_id)
        if timer is None:
            del owners[function]
            continue
        if parse_hhmm(timer["end"]) == minute:
            to_stop.setdefault(timer_id, []).append(function)
            del owners[function]

    to_start: list[str] = []
    for timer in timers:
        if starts_at(timer, weekday, minute):
            to_start.append(timer["id"])
            for function in FUNCTIONS[timer["mode"]]:
                owners[function] = timer["id"]
    # A function another timer takes over this same minute stays on.
    for timer_id in list(to_stop):
        to_stop[timer_id] = sorted(
            f for f in to_stop[timer_id] if owners.get(f) is None
        )
        if not to_stop[timer_id]:
            del to_stop[timer_id]
    return to_start, to_stop, owners

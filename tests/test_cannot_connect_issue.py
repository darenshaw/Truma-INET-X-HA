#!/usr/bin/env python3
"""Offline checks for the "can't connect although in range" repair (issue #28).

Home Assistant titles the re-pair card "Authentication expired", which reads
like a password problem. The coordinator now raises its own issue beside it,
saying what is known, and records how each round of the session loop ended.
What it pins:

1. at the failure threshold both the re-pair card and the issue appear, and
   the issue carries the panel, signal, scanner and slot use,
2. a full proxy is named as full; slots never reported say so,
3. the next good connect clears the issue and is recorded with what carried
   it,
4. a round that ended after a session came up is a disconnect with its
   reason; one that never came up is a failed connect with the slots; a stop
   or a finished poll is not recorded,
5. a sensor refresh that throws costs nothing.

Run: ``python3 tests/test_cannot_connect_issue.py``
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_no_route_issue import COORD, CONST, IR, PANEL, _Info, _set_adverts  # noqa: E402

SLOTS = sys.modules["truma_pkg.slots"]
PROXY = "Truma Bluetooth Proxy (A8:42:E3:B9:B0:5A)"
ISSUE = f"{CONST.DOMAIN}.{CONST.cannot_connect_issue_id(PANEL)}"


def _uses(free: int):
    return SLOTS.slot_uses(
        [types.SimpleNamespace(source="A8:42:E3:B9:B0:5A", slots=3, free=free,
                               allocated=["C0:FF:EE:00:00:01"])],
        lambda _s: PROXY,
    )


def _world(free: int | None) -> None:
    COORD.async_slot_uses = lambda _hass: [] if free is None else _uses(free)
    COORD.async_panel_signal = lambda _hass, _name: ("A8:42:E3:B9:B0:5A", -63)
    COORD.async_scanner_name = lambda _source: PROXY


class _Entry:
    def __init__(self) -> None:
        self.reauths = 0

    def async_start_reauth(self, _hass) -> None:
        self.reauths += 1


class _Coord:
    hass = object()
    unique_id = PANEL
    poll_interval = 0

    def __init__(self) -> None:
        self.history = COORD.ConnectionHistory()
        self.config_entry = _Entry()
        self._failures_in_range = 0
        self._session_ok = False
        self._stop = False
        self._end_reason = None
        self._last_kind = "rpa"
        self.refreshes = 0

    def async_update_listeners(self) -> None:
        self.refreshes += 1

    _cannot_connect_issue_id = COORD.TrumaCoordinator._cannot_connect_issue_id
    _async_raise_cannot_connect = COORD.TrumaCoordinator._async_raise_cannot_connect
    _async_clear_cannot_connect = COORD.TrumaCoordinator._async_clear_cannot_connect
    _record = COORD.TrumaCoordinator._record
    _record_connected = COORD.TrumaCoordinator._record_connected
    _record_round_end = COORD.TrumaCoordinator._record_round_end
    _note_failure_in_range = COORD.TrumaCoordinator._note_failure_in_range


def test_threshold_raises_the_card_and_the_explanation() -> None:
    IR.__init__()
    _set_adverts(_Info(name=PANEL))
    _world(free=0)
    c = _Coord()
    for _ in range(COORD._FAILURES_BEFORE_REPAIR):
        c._note_failure_in_range()
    assert c.config_entry.reauths == 1, "the re-pair card must stay"
    assert ISSUE in IR.active, IR.active
    issue = IR.active[ISSUE]
    assert issue["translation_key"] == CONST.ISSUE_CANNOT_CONNECT
    assert issue["is_fixable"] is False
    ph = issue["translation_placeholders"]
    assert ph["name"] == PANEL and ph["rssi"] == "-63 dBm", ph
    assert ph["heard_by"] == PROXY
    assert ph["slots"] == f"{PROXY}: 3 of 3 in use", ph
    assert ph["full"].startswith("Yes"), ph
    assert c.history.events[-1]["event"] == "repair_asked"


def test_unreported_slots_say_so() -> None:
    IR.__init__()
    _world(free=None)
    c = _Coord()
    c._async_raise_cannot_connect()
    ph = IR.active[ISSUE]["translation_placeholders"]
    assert ph["slots"] == "not reported" and ph["full"] == "No", ph


def test_a_good_connect_clears_it_and_is_recorded() -> None:
    IR.__init__()
    _world(free=1)
    c = _Coord()
    c._async_raise_cannot_connect()
    c._record_connected(types.SimpleNamespace(transport="proxy"))
    assert ISSUE not in IR.active
    last = c.history.events[-1]
    assert last["event"] == "connected" and last["via"] == PROXY, last
    assert last["transport"] == "proxy" and last["address_kind"] == "rpa"
    assert c.history.connected_via == PROXY
    assert c.refreshes >= 1, "the sensors were not told"


def test_how_each_round_ended() -> None:
    _world(free=0)
    c = _Coord()
    # Came up, then dropped: a disconnect, with the panel's name taken off.
    c._session_ok = True
    c._end_reason = f"Truma {PANEL}: no data for 90s"
    c._record_round_end(True, None)
    assert c.history.last_disconnect_reason == "no data for 90s"

    # Never came up: a failed connect, with the proxy's slots at that moment.
    c._session_ok = False
    c._record_round_end(False, f"Truma {PANEL}: ESP_GATT_ERROR")
    failed = c.history.events[-1]
    assert failed["event"] == "connect_failed" and failed["error"] == "ESP_GATT_ERROR"
    assert failed["slots"][0]["in_use"] == 3
    assert c.history.failed_in_a_row == 1

    before = len(c.history.events)
    # A finished poll and a stop are the plan, not faults.
    c._session_ok, c.poll_interval = True, 300
    c._record_round_end(True, None)
    c.poll_interval = 0
    c._stop = True
    c._record_round_end(True, None)
    c._session_ok = False
    c._record_round_end(False, "cancelled")
    assert len(c.history.events) == before, c.history.events


def test_a_refresh_that_throws_costs_nothing() -> None:
    _world(free=1)
    c = _Coord()

    def _boom() -> None:
        raise RuntimeError("listener broke")

    c.async_update_listeners = _boom
    c._record("connect_failed", error="x")
    assert c.history.failed_in_a_row == 1


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")
    print("cannot-connect repair: all checks OK")

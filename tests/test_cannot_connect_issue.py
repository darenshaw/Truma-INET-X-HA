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
   it -- not with whatever hears the panel best, which is often another adapter,
4. a round that ended after a session came up is a disconnect with its
   reason; one that never came up is a failed connect with the slots; a stop
   or a finished poll is not recorded,
5. a sensor refresh that throws costs nothing,
6. with the only proxy offline there is no re-pair card, only a repair that
   says so, which goes when the proxy is back; another way to the panel, or
   not knowing, leaves everything as it was.

Run: ``python3 tests/test_cannot_connect_issue.py``
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_no_route_issue import BT, COORD, CONST, IR, PANEL, _Info, _set_adverts  # noqa: E402

SLOTS = sys.modules["truma_pkg.slots"]
PROXY = "Truma Bluetooth Proxy (A8:42:E3:B9:B0:5A)"
DONGLE_SOURCE = "00:1A:7D:00:00:01"
DONGLE = f"hci0 ({DONGLE_SOURCE})"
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
    COORD.async_panel_rssi_at = lambda _hass, _name, source: {
        "A8:42:E3:B9:B0:5A": -63, DONGLE_SOURCE: -78}.get(source)
    COORD.async_scanner_name = {"A8:42:E3:B9:B0:5A": PROXY, DONGLE_SOURCE: DONGLE}.get


def _link(transport: str, source: str | None):
    """A live client, carried by the adapter or proxy ``source``."""
    scanner = types.SimpleNamespace(source=source) if source else None
    return types.SimpleNamespace(transport=transport, link_scanner=scanner)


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
        self._failures_proxy_offline = 0
        self._no_route_misses = 0
        self._session_ok = False
        self._stop = False
        self._end_reason = None
        self._last_kind = "rpa"
        self.refreshes = 0
        self._history_keeper = types.SimpleNamespace(schedule_save=lambda: None)

    def async_update_listeners(self) -> None:
        self.refreshes += 1

    _cannot_connect_issue_id = COORD.TrumaCoordinator._cannot_connect_issue_id
    _async_raise_cannot_connect = COORD.TrumaCoordinator._async_raise_cannot_connect
    _async_clear_cannot_connect = COORD.TrumaCoordinator._async_clear_cannot_connect
    _slot_record = COORD.TrumaCoordinator._slot_record
    _record = COORD.TrumaCoordinator._record
    _record_connected = COORD.TrumaCoordinator._record_connected
    _record_round_end = COORD.TrumaCoordinator._record_round_end
    _note_failure_in_range = COORD.TrumaCoordinator._note_failure_in_range
    _async_note_proxy_offline = COORD.TrumaCoordinator._async_note_proxy_offline
    _async_clear_proxy_offline = COORD.TrumaCoordinator._async_clear_proxy_offline
    _async_note_no_route = COORD.TrumaCoordinator._async_note_no_route


OFFLINE = f"{CONST.DOMAIN}.{CONST.proxy_offline_issue_id(PANEL)}"


def _proxies(online: dict | None, scanners=()) -> None:
    sys.modules["truma_pkg.proxies"].async_proxies_online = lambda _hass: online
    hab = sys.modules["habluetooth"]
    hab.get_manager = lambda: types.SimpleNamespace(
        async_current_scanners=lambda: list(scanners)
    )


def test_an_offline_proxy_is_not_a_lost_pairing() -> None:
    """The panel is still on record as heard, by a proxy that has gone."""
    IR.__init__()
    _set_adverts(_Info(name=PANEL))
    _world(free=None)
    _proxies({"atom-lite": False})
    c = _Coord()
    for n in range(1, 2 * COORD._FAILURES_BEFORE_REPAIR):
        c._async_note_no_route()
        c._note_failure_in_range()
        assert (OFFLINE in IR.active) == (n >= COORD._FAILURES_BEFORE_PROXY_OFFLINE), n
    assert c.config_entry.reauths == 0, "asked to pair again for nothing"
    assert set(IR.active) == {OFFLINE}, IR.active
    assert IR.active[OFFLINE]["translation_placeholders"]["proxies"] == "atom-lite"
    assert [e["event"] for e in c.history.events] == ["proxy_offline"]
    # Also once the panel is no longer on record as heard.
    _set_adverts()
    c._note_failure_in_range()
    assert c.config_entry.reauths == 0 and OFFLINE in IR.active
    # Back, and the panel still refuses: now it is the panel, from a clean count.
    _set_adverts(_Info(name=PANEL))
    _proxies({"atom-lite": True})
    for _ in range(COORD._FAILURES_BEFORE_REPAIR):
        c._note_failure_in_range()
    assert OFFLINE not in IR.active and c.config_entry.reauths == 1


def test_a_good_connect_clears_the_proxy_repair() -> None:
    IR.__init__()
    _world(free=1)
    _proxies({"atom-lite": False})
    c = _Coord()
    for _ in range(COORD._FAILURES_BEFORE_PROXY_OFFLINE):
        c._note_failure_in_range()
    assert OFFLINE in IR.active
    c._record_connected(_link("proxy", "A8:42:E3:B9:B0:5A"))
    assert OFFLINE not in IR.active


def test_only_a_known_dead_end_counts() -> None:
    only = COORD.async_offline_only
    _proxies({"a": False, "b": False})
    assert only(None) == ["a", "b"]
    for online, scanners in (
        ({"a": False, "b": True}, ()),  # the other proxy can
        ({"a": False}, (object(),)),  # a local adapter can
        (None, ()),  # no proxies, or not known
    ):
        _proxies(online, scanners)
        assert only(None) == [], (online, scanners)
    _proxies({"a": False})
    sys.modules["habluetooth"].get_manager = None
    assert only(None) == [], "not readable is not offline"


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
    c._record_connected(_link("proxy", "A8:42:E3:B9:B0:5A"))
    assert ISSUE not in IR.active
    last = c.history.events[-1]
    assert last["event"] == "connected" and last["via"] == PROXY, last
    assert last["transport"] == "proxy" and last["address_kind"] == "rpa"
    assert c.history.connected_via == PROXY
    assert c.refreshes >= 1, "the sensors were not told"


def test_the_record_names_the_link_not_the_loudest_scanner() -> None:
    """Measured on the van 2026-12-25: a USB adapter carried the link while a
    proxy heard the panel better, and the record named the proxy."""
    _world(free=1)  # the proxy is the one that hears the panel best
    c = _Coord()
    c._record_connected(_link("local", DONGLE_SOURCE))
    last = c.history.events[-1]
    assert last["via"] == DONGLE and last["transport"] == "local", last
    assert last["rssi"] == -78, "the signal must be the carrying adapter's"
    assert c.history.connected_via == DONGLE


def test_an_unknown_path_is_not_guessed() -> None:
    _world(free=1)
    c = _Coord()
    c._record_connected(_link("local", None))
    last = c.history.events[-1]
    assert last["via"] == "local", last
    assert last.get("rssi") is None, last


def test_the_signal_is_read_at_one_adapter() -> None:
    def device(source, rssi):
        return types.SimpleNamespace(
            scanner=types.SimpleNamespace(source=source),
            advertisement=types.SimpleNamespace(rssi=rssi),
        )

    # The dongle reports the identity address, the proxy the one on air.
    heard = {"74:B8:39:00:00:01": [device(DONGLE_SOURCE, -64)],
             "43:94:0B:00:00:01": [device("A8:42:E3:B9:B0:5A", -55)]}
    _set_adverts(*(_Info(name=PANEL, address=a) for a in heard))
    BT.bluetooth.async_scanner_devices_by_address = (
        lambda _hass, address, connectable: heard[address]
    )
    assert BT.async_panel_rssi_at(None, PANEL, DONGLE_SOURCE) == -64
    assert BT.async_panel_rssi_at(None, PANEL, "A8:42:E3:B9:B0:5A") == -55
    assert BT.async_panel_rssi_at(None, PANEL, "nobody") is None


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

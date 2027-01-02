#!/usr/bin/env python3
"""Offline checks for the connection record and what reads it (issue #28).

A link dropped at 03:00 and the log said nothing about why: the detail was in
debug lines nobody had switched on. What it pins:

1. the record keeps drops, failed connects and connects, oldest first, at a
   bounded length, with the figures the sensors show,
2. back-to-back connects (poll mode) are one line with a count, so they do
   not push the drops out,
3. a reason that is really a traceback is cut short, and nothing a caller can
   pass makes ``record`` raise,
4. the link sensors read those figures, stay available while the link is
   down, and sit in the diagnostic section,
5. the diagnostics download carries the record, the slot use and the version,
   with every address in them redacted and the counts kept,
6. the record carries on over a restart, which is marked in it, and a damaged
   one on disk costs nothing.

Run: ``python3 tests/test_connection_history.py``
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stubs  # noqa: E402

stubs.install_homeassistant()
BUS = stubs.load("bus")
stubs.load("const")
HISTORY = stubs.load("history")
SLOTS = stubs.load("slots")
stubs.mod("truma_pkg.coordinator", TrumaCoordinator=object, TrumaConfigEntry=object)
stubs.load("profiles")
stubs.load("entity")
SENSOR = stubs.load("sensor")
DIAG = stubs.load("diagnostics")

LEAK = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b|iNetX-[0-9A-Fa-f]{6}")
PROXY_NAME = "Truma Bluetooth Proxy (A8:42:E3:B9:B0:5A)"


class _Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 24, 2, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=30)
        return self.now


def _history(length: int = 30):
    return HISTORY.ConnectionHistory(length=length, clock=_Clock())


def test_the_record_keeps_what_happened_and_the_figures() -> None:
    h = _history()
    h.record(HISTORY.CONNECTED, via=PROXY_NAME, transport="proxy", rssi=-63)
    h.record(HISTORY.DISCONNECTED, reason="the link was closed from outside")
    h.record(HISTORY.CONNECT_FAILED, error="ESP_GATT_ERROR", rssi=-64)
    h.record(HISTORY.CONNECT_FAILED, error="timeout")

    events = h.events
    assert [e["event"] for e in events] == [
        "connected", "disconnected", "connect_failed", "connect_failed"
    ], events
    assert events[0]["via"] == PROXY_NAME and events[0]["rssi"] == -63
    assert h.last_disconnect_reason == "the link was closed from outside"
    assert h.last_disconnect_at is not None
    assert h.failed_in_a_row == 2
    assert h.connected_via == PROXY_NAME
    assert h.rssi == -64, "the latest strength heard is the one shown"

    h.record(HISTORY.CONNECTED, via=PROXY_NAME)
    assert h.failed_in_a_row == 0, "a connect that worked ends the run"
    # Timestamps are UTC ISO, so a download lines up with any log.
    assert events[0]["at"].endswith("+00:00"), events[0]["at"]


def test_poll_connects_are_one_line() -> None:
    h = _history()
    for _ in range(5):
        h.record(HISTORY.CONNECTED, via=PROXY_NAME)
    assert len(h.events) == 1 and h.events[0]["times"] == 5, h.events
    h.record(HISTORY.DISCONNECTED, reason="x")
    h.record(HISTORY.CONNECTED, via=PROXY_NAME)
    assert [e.get("times", 1) for e in h.events] == [5, 1, 1]


def test_a_session_restart_is_named_and_is_not_a_drop() -> None:
    h = _history()
    h.record(HISTORY.CONNECTED, via=PROXY_NAME)
    h.record(HISTORY.SESSION_RESTARTED, reason="no data for 90s", attempt=1)
    h.record(HISTORY.CONNECTED, via=PROXY_NAME)
    assert [e["event"] for e in h.events] == [
        "connected", "session_restarted", "connected"
    ]
    assert h.events[1]["reason"] == "no data for 90s"
    assert h.last_disconnect_at is None and h.failed_in_a_row == 0
    h.record(HISTORY.DISCONNECTED, reason="x")
    # The link's whole life, not only the part since the restart.
    assert h.events[-1]["connected_for_s"] == 90, h.events[-1]


def test_bounded_and_never_raises() -> None:
    h = _history(length=3)
    for n in range(10):
        h.record(HISTORY.CONNECT_FAILED, error=f"attempt {n}")
    assert [e["error"] for e in h.events] == ["attempt 7", "attempt 8", "attempt 9"]
    assert h.failed_in_a_row == 10, "the count is not limited by the record"

    h.record(HISTORY.DISCONNECTED, reason="x" * 1000)
    assert len(h.last_disconnect_reason) <= 200

    class _Bad:
        def __str__(self) -> str:
            raise ValueError("no")

    broken = HISTORY.ConnectionHistory(clock=lambda: 1 / 0)
    broken.record(HISTORY.CONNECTED)  # a clock that fails costs the record
    assert broken.events == []
    h.record(HISTORY.DISCONNECTED, reason=_Bad())  # nor does a bad value
    json.dumps(h.as_dict())


def test_the_record_survives_a_restart() -> None:
    before = _history()
    before.record(HISTORY.CONNECTED, via=PROXY_NAME)
    before.record(HISTORY.DISCONNECTED, reason="no data for 90s")
    before.record(HISTORY.CONNECTED, via=PROXY_NAME)
    saved = json.loads(json.dumps(before.saved()))

    after = _history()
    after.restore(saved)
    after.record(HISTORY.CONNECTED, via=PROXY_NAME)
    assert [e["event"] for e in after.events] == [
        "connected", "disconnected", "connected", "record_resumed", "connected"
    ], "a connect on each side of a restart is two connects"
    assert after.last_disconnect_reason == "no data for 90s"
    assert after.last_disconnect_at == before.last_disconnect_at
    assert after.since == before.since
    # Restarts in a row are one line, and the cap still holds.
    again = _history(length=4)
    again.restore(after.saved())
    third = _history(length=4)
    third.restore(again.saved())
    assert third.events[-1]["event"] == "record_resumed"
    assert third.events[-1]["times"] == 2 and len(third.events) <= 4, third.events


def test_a_damaged_record_costs_nothing() -> None:
    for data in (None, [], {}, {"events": 1}, {"events": []}, {"events": ["x", {}]},
                 {"events": [{"at": "x", "event": "connected"}], "since": "yesterday"}):
        h = _history()
        h.restore(data)
        assert h.events == [], data
        h.record(HISTORY.CONNECTED)
        assert len(h.events) == 1


def test_the_keeper_never_writes_over_what_it_has_not_read() -> None:
    disk: dict = {}

    class _Store:
        def __init__(self, *_a) -> None:
            pass

        async def async_load(self):
            return disk.get("record")

        async def async_save(self, data) -> None:
            disk["record"] = json.loads(json.dumps(data))

    stubs.mod("homeassistant.helpers.storage", Store=_Store)
    first = _history()
    keeper = HISTORY.HistoryKeeper(None, "e", first)
    first.record(HISTORY.DISCONNECTED, reason="x")
    asyncio.run(keeper.async_flush())
    assert disk == {}, "stopped before the saved record was read"
    asyncio.run(keeper.async_load())
    asyncio.run(keeper.async_flush())

    second = _history()
    asyncio.run(HISTORY.HistoryKeeper(None, "e", second).async_load())
    assert second.last_disconnect_reason == "x"
    keeper.schedule_save()  # this store has no delayed save: logged, not raised


def test_slot_snapshot_for_a_record() -> None:
    uses = SLOTS.slot_uses(
        [types.SimpleNamespace(source="A8:42:E3:B9:B0:5A", slots=3, free=0,
                               allocated=["C0:FF:EE:00:00:01", "C0:FF:EE:00:00:02"])],
        lambda _s: PROXY_NAME,
    )
    snap = HISTORY.slots_for_record(uses)
    assert snap == [{"adapter": PROXY_NAME, "in_use": 3, "slots": 3,
                     "held_by": ["C0:FF:EE:00:00:01", "C0:FF:EE:00:00:02"]}], snap
    assert HISTORY.slots_for_record([]) is None


def _coordinator(history):
    coordinator = stubs.FakeCoordinator(BUS.Bus())
    coordinator.history = history
    coordinator.data.connected = False
    return coordinator


def test_link_sensors_read_the_record_while_the_link_is_down() -> None:
    h = _history()
    h.record(HISTORY.CONNECTED, via=PROXY_NAME, rssi=-63)
    h.record(HISTORY.DISCONNECTED, reason="no data for 90s")
    h.record(HISTORY.CONNECT_FAILED, error="timeout")
    coordinator = _coordinator(h)

    made = stubs.setup_platform(SENSOR, coordinator, include_link=True)
    link = {e._attr_translation_key: e for e in made if getattr(e, "_link_entity", False)}
    assert set(link) == {
        "last_disconnect", "last_disconnect_reason", "failed_connects",
        "connected_via", "signal_strength",
    }, set(link)
    assert link["last_disconnect"].native_value == h.last_disconnect_at
    assert link["last_disconnect_reason"].native_value == "no data for 90s"
    assert link["failed_connects"].native_value == 1
    assert link["connected_via"].native_value == PROXY_NAME
    assert link["signal_strength"].native_value == -63
    for entity in link.values():
        assert entity.available, f"{entity._attr_translation_key} gated on the link"
        assert entity._attr_entity_category == "diagnostic"
    assert link["signal_strength"]._attr_entity_registry_enabled_default is False
    # One per panel, on the panel's device.
    assert len({e._attr_unique_id for e in link.values()}) == 5

    # Every name is translated in all three files.
    for name in ("strings.json", "translations/en.json", "translations/de.json"):
        sensors = json.loads((stubs.SRC / name).read_text())["entity"]["sensor"]
        assert set(link) <= set(sensors), (name, set(link) - set(sensors))


def test_the_download_carries_the_record_with_addresses_redacted() -> None:
    h = _history()
    h.record(HISTORY.CONNECTED, via=PROXY_NAME, rssi=-63)
    h.record(
        HISTORY.CONNECT_FAILED,
        error="Truma iNetX-EA71A2: 6D:FD:7A:29:35:84: ESP_GATT_ERROR",
        slots=[{"adapter": PROXY_NAME, "in_use": 3, "slots": 3,
                "held_by": ["C0:FF:EE:00:00:01"]}],
    )
    coordinator = types.SimpleNamespace(
        data=BUS.Bus(), unique_id="Truma iNetX-EA71A2", last_update_success=True,
        address_kind="rpa", session_transport="proxy", writes_unconfirmed=0,
        history=h,
    )
    entry = types.SimpleNamespace(runtime_data=coordinator, as_dict=lambda: {"title": "x"})
    download = asyncio.run(DIAG.async_get_config_entry_diagnostics(None, entry))
    blob = json.dumps(download)

    assert not LEAK.findall(blob), LEAK.findall(blob)
    record = download["connection_history"]
    assert record["failed_connects_in_a_row"] == 1
    failed = record["events"][-1]
    assert failed["slots"][0]["in_use"] == 3 and failed["slots"][0]["slots"] == 3
    assert failed["slots"][0]["held_by"] == [DIAG.REDACTED]
    assert "ESP_GATT_ERROR" in failed["error"], "the error itself survives"
    assert record["connected_via"].startswith("Truma Bluetooth Proxy")
    assert "integration_version" in download
    assert "bluetooth_slots" in download


if __name__ == "__main__":
    stubs.run_tests(globals(), "connection history")

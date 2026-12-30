#!/usr/bin/env python3
"""Offline checks for asking to re-pair, and for reconnecting on the panel's return.

Both come from WomoNET/ha-truma-inetx. What it pins:

1. connects that keep failing with the panel advertising ask Home Assistant
   to re-pair, once, at the threshold,
2. failures with the panel silent (off, out of range) never do,
3. a panel heard again after a silence wakes the reconnect wait at once,
   while the ordinary stream of adverts does not.

Run: ``python3 tests/test_repair_and_return.py``
"""

from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stubs  # noqa: E402

stubs.install_homeassistant()
stubs.stub_transport()
stubs.load("bus")
stubs.load("const")
COORD = stubs.load("coordinator")


class _Entry:
    def __init__(self) -> None:
        self.reauths = 0

    def async_start_reauth(self, _hass) -> None:
        self.reauths += 1


class _Coord:
    unique_id = "Truma iNetX-FFB4D1"
    hass = None

    def __init__(self) -> None:
        self.config_entry = _Entry()
        self._failures_in_range = 0
        self._session_ok = False
        self._last_heard = None
        self._stop = False
        self._connected_event = asyncio.Event()
        self._wake_event = asyncio.Event()

    def _async_raise_cannot_connect(self, *_a, **_kw) -> None:
        """The connection record is tested in test_connection_history.py."""

    _note_failure_in_range = COORD.TrumaCoordinator._note_failure_in_range
    # Every proxy is online here; test_cannot_connect_issue.py has the other case.
    _async_note_proxy_offline = staticmethod(lambda: False)
    _on_panel_heard = COORD.TrumaCoordinator._on_panel_heard


def _advertising(on: bool) -> None:
    COORD.async_panel_advertising = lambda *_a: on


def test_failures_in_range_ask_to_pair_again_once() -> None:
    _advertising(True)
    coord = _Coord()
    for _ in range(COORD._FAILURES_BEFORE_REPAIR * 2):
        coord._note_failure_in_range()
    assert coord.config_entry.reauths == 1, coord.config_entry.reauths


def test_a_silent_panel_is_not_a_lost_pairing() -> None:
    _advertising(False)
    coord = _Coord()
    for _ in range(COORD._FAILURES_BEFORE_REPAIR * 2):
        coord._note_failure_in_range()
    assert coord.config_entry.reauths == 0


def test_a_session_that_ran_is_not_counted() -> None:
    _advertising(True)
    coord = _Coord()
    coord._session_ok = True
    for _ in range(COORD._FAILURES_BEFORE_REPAIR * 2):
        coord._note_failure_in_range()
    assert coord.config_entry.reauths == 0


def test_only_a_return_wakes_the_reconnect() -> None:
    async def scenario() -> None:
        coord = _Coord()
        loop = asyncio.get_running_loop()
        now = [1000.0]
        loop.time = lambda: now[0]  # type: ignore[method-assign]

        coord._on_panel_heard()
        now[0] += 1
        coord._on_panel_heard()
        assert not coord._wake_event.is_set(), "every advert woke the backoff"

        now[0] += COORD._PANEL_GONE_AFTER + 1
        coord._on_panel_heard()
        assert coord._wake_event.is_set(), "the panel's return did not wake it"

        coord._wake_event.clear()
        coord._connected_event.set()
        now[0] += COORD._PANEL_GONE_AFTER + 1
        coord._on_panel_heard()
        assert not coord._wake_event.is_set(), "woke a coordinator already connected"

    asyncio.run(scenario())


if __name__ == "__main__":
    stubs.run_tests(globals(), "re-pair prompt and return reconnect")

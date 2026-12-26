#!/usr/bin/env python3
"""Offline checks for the minimum requirements check and its record.

What it pins:

1. versions compare as numbers, and one that can't be read is not "old",
2. each problem is found on its own terms: a dongle on a new kernel only when
   there is no proxy, and nothing at all when the proxies could not be read,
3. one fixable repair per old proxy, cleared when it is updated and left alone
   when the proxies could not be read,
4. the record keeps the first check, adds one entry per change and none for a
   check that found the same, counts drops on the setup they happened on, and
   carries no Bluetooth address,
5. every text exists in every language, naming only what it is given,
6. the minimum the check enforces is the one HACS is told.

Run: ``python3 tests/test_requirements.py``
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_no_route_issue import CONST, IR  # noqa: E402
import stubs  # noqa: E402

PROXIES = sys.modules["truma_pkg.proxies"]
stubs.mod("homeassistant.const", __version__="2026.12.3")
REQ = stubs.load("requirements")

NS = types.SimpleNamespace
MAC = "A8:42:E3:B9:B0:5A"
GOOD = {"entry_id": "p", "name": "Van proxy", "version": "2026.12.2"}
OLD = GOOD | {"version": "2026.10.1"}


class _Store:
    def __init__(self) -> None:
        self.data = None

    def async_delay_save(self, data, _delay) -> None:
        self.data = data()


def _world(proxies=(), *, kernel="6.12.47-haos", local=True, connectable=True) -> None:
    PROXIES.async_proxy_versions = lambda _hass: (
        None if proxies is None else list(proxies)
    )
    REQ._kernel = lambda: kernel
    REQ._scanners = lambda: [NS(name=f"hci0 ({MAC})", connectable=connectable)] if local else []


def _found(**kw) -> list[str]:
    _world(**kw)
    return REQ.problems(REQ.async_snapshot(None))


def test_versions() -> None:
    assert REQ.version_tuple("2026.12.0b3") == (2026, 12, 0)
    assert REQ.version_tuple("6.19") == (6, 19, 0)
    assert REQ.is_older("2026.9.4", "2026.12.0") and not REQ.is_older("2026.12.0", "2026.12.0")
    assert not REQ.is_older("dev", "2026.12.0") and not REQ.is_older(None, "2026.12.0")


def test_each_problem() -> None:
    assert _found(proxies=[GOOD]) == []
    assert _found(proxies=[GOOD, OLD]) == [REQ.OLD_PROXY]
    assert _found(kernel="6.19.0") == [REQ.DONGLE_KERNEL]
    assert _found(kernel="6.18.44") == [] and _found(kernel=None) == []
    assert _found(proxies=[GOOD], kernel="7.0.1") == [], "the proxy carries it"
    assert _found(proxies=None, kernel="7.0.1") == [], "not read is not absent"
    assert _found(connectable=False) == [REQ.LISTEN_ONLY]
    assert _found(local=False) == [], "nothing listening yet is not listen-only"
    const = sys.modules["homeassistant.const"]
    const.__version__ = "2025.2.5"
    try:
        assert _found(proxies=[GOOD]) == [REQ.OLD_HOME_ASSISTANT]
    finally:
        const.__version__ = "2026.12.3"


def _sync() -> None:
    IR.issues = [tuple(key.split(".", 1)) for key in IR.active]
    REQ._async_sync_issues(None, REQ.async_snapshot(None))


def test_repairs_come_and_go() -> None:
    IR.__init__()
    IR.async_get = lambda _hass: IR
    unrelated = f"{CONST.DOMAIN}.no_route"
    IR.active[unrelated] = {}
    _world([OLD, GOOD | {"entry_id": "q"}])
    _sync()
    issue = f"{CONST.DOMAIN}.old_proxy_p"
    assert set(IR.active) == {unrelated, issue}, IR.active
    assert IR.active[issue]["is_fixable"] and IR.active[issue]["data"] == {"entry_id": "p"}
    _world(None)
    _sync()
    assert issue in IR.active, "unreadable proxies were taken for updated ones"
    _world([GOOD])
    _sync()
    assert set(IR.active) == {unrelated}, IR.active


def _watch(connected=False):
    IR.__init__()
    IR.async_get = lambda _hass: IR
    IR.issues = []
    store = _Store()
    REQ._store = lambda _hass, _entry_id: store
    return REQ.RequirementsWatch(None, "e", lambda: connected), store


def test_the_record() -> None:
    watch, store = _watch()
    _world([OLD])
    # Before the first check of a run: held, then counted on what it finds.
    watch.note_connection(True, f"Van proxy ({MAC})")
    assert store.data is None and not watch.records
    asyncio.run(watch.async_check())
    asyncio.run(watch.async_check())
    watch.note_connection(False)
    assert len(watch.records) == 1, "an unchanged setup was recorded twice"
    first = watch.records[0]
    assert first["drops"] == 1 and first["connected_via"] == "Van proxy", first
    assert first["problems"] == [REQ.OLD_PROXY] and first["last_connected"]

    _world([GOOD])
    asyncio.run(watch.async_check())
    assert [r["proxies"][0]["esphome_version"] for r in watch.records] == [
        "2026.10.1", "2026.12.2"]
    assert watch.records[1]["drops"] == 0 and watch.records[1]["last_connected"] is None

    for n in range(40):
        _world([GOOD | {"version": f"2027.1.{n}"}])
        asyncio.run(watch.async_check())
    assert len(watch.records) == REQ.RECORDS_KEPT and watch.records[0] is first
    assert watch.records[-1]["proxies"][0]["esphome_version"] == "2027.1.39"
    blob = json.dumps([store.data, watch.as_dict()])
    assert MAC not in blob and "hci0" in blob, blob[:300]


def test_a_check_that_fails_costs_nothing() -> None:
    watch, _store = _watch()
    REQ._scanners = PROXIES.async_proxy_versions = None
    asyncio.run(watch.async_check())
    assert watch.records == [] and watch.as_dict()["now"] is None
    assert REQ.async_install_check(None) == ([], {})


def test_the_texts() -> None:
    given = {"home_assistant", "min_home_assistant", "min_esphome", "kernel", "proxies"}
    fix = given | {"proxy", "version", "users"}
    for name in ("strings.json", "translations/en.json", "translations/de.json"):
        text = json.loads((stubs.SRC / name).read_text())
        for step in REQ.INSTALL_STEPS:
            used = set(re.findall(r"{(\w+)}", json.dumps(text["config"]["step"][step])[1:-1]))
            assert used <= given, (name, step, used)
        issues = text["issues"]
        assert {REQ.OLD_HOME_ASSISTANT, REQ.DONGLE_KERNEL, REQ.OLD_PROXY} <= set(issues)
        flow = issues[REQ.OLD_PROXY]["fix_flow"]
        steps = flow["step"]
        assert set(steps["init"]["menu_options"]) == {
            "update_now", "update_steps", "turn_off", "ignore"}
        for step in steps.values():
            for part in (step["title"], step["description"]):
                assert set(re.findall(r"{(\w+)}", part)) <= fix, (name, part)
        used = set(re.findall(r'reason="(\w+)"', (stubs.SRC / "repairs.py").read_text()))
        assert used == set(flow["abort"]), (name, used)


def test_hacs_is_told_the_same_minimum() -> None:
    hacs = json.loads((stubs.ROOT / "hacs.json").read_text())
    assert hacs["homeassistant"] == REQ.MIN_HOME_ASSISTANT


if __name__ == "__main__":
    stubs.run_tests(globals(), "requirements")

#!/usr/bin/env python3
"""Offline checks for the phone alert when the panel stays out of reach.

What it pins:

1. a short drop sends nothing, and a long one sends one message, not one per tick,
2. the phones that were told it is offline are the ones told it is back,
3. nothing is sent with no phone chosen, and choosing one while it is already
   offline works without a reload,
4. a phone that is gone, or one that fails, does not stop the others,
5. only phones with the Home Assistant app are offered.

Run: ``python3 tests/test_offline_alert.py``
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stubs  # noqa: E402

stubs.install_homeassistant()
stubs.load("const")
ALERT = stubs.load("offline_alert")


class _World:
    def __init__(self, phones=("mobile_app_a",), minutes=10, language="en") -> None:
        self.now, self.sent, self._tasks = 0.0, [], []
        self.actions = {"mobile_app_a": 1, "mobile_app_b_c": 1, "notify": 1}
        self.options = {"alert_phones": list(phones), "alert_after_minutes": minutes}
        self.link = NS(connected=True)
        world = self

        class _Services:
            def async_services(self):
                return {"notify": world.actions}

            def has_service(self, _domain, name):
                return name in world.actions

            async def async_call(self, _domain, name, data, blocking):
                if name == "mobile_app_b_c":
                    raise RuntimeError("no internet")
                world.sent.append((name, data["title"], data["message"]))

        self.hass = NS(loop=NS(time=lambda: self.now), services=_Services(),
                       config=NS(language=language),
                       async_create_task=self._tasks.append)
        self.alert = ALERT.OfflineAlert(
            self.hass, NS(entry_id="e", title="Van", options=self.options),
            NS(data=self.link, async_add_listener=lambda _cb: (lambda: None)))
        self.alert.async_start()

    def set(self, connected: bool) -> None:
        self.link.connected = connected
        self.alert._note_link()
        self._run()

    def wait(self, seconds: int) -> None:
        for _ in range(seconds // 30):
            self.now += 30
            asyncio.run(self.alert._async_tick())
            self._run()

    def _run(self) -> None:
        while self._tasks:
            asyncio.run(self._tasks.pop(0))


def test_short_drops_are_quiet() -> None:
    w = _World()
    for _ in range(5):
        w.set(False)
        w.wait(570)
        w.set(True)
        w.wait(60)
    assert w.sent == [], w.sent


def test_one_message_each_way() -> None:
    w = _World()
    w.set(False)
    w.wait(3600)
    assert len(w.sent) == 1 and "10 minutes" in w.sent[0][2] and "Van" in w.sent[0][2], w.sent
    w.options["alert_phones"] = []
    w.set(True)
    w.set(True)
    assert [t for _p, t, _m in w.sent] == ["Truma is offline", "Truma is back"], w.sent


def test_chosen_while_offline() -> None:
    w = _World(phones=())
    w.set(False)
    w.wait(1200)
    assert w.sent == []
    w.options["alert_phones"] = ["mobile_app_a"]
    w.wait(30)
    assert len(w.sent) == 1


def test_one_bad_phone_does_not_stop_the_others() -> None:
    w = _World(phones=("mobile_app_gone", "mobile_app_b_c", "mobile_app_a"), language="de-AT")
    w.set(False)
    w.wait(600)
    assert [(p, t) for p, t, _m in w.sent] == [("mobile_app_a", "Truma ist offline")], w.sent


def test_only_phones_are_offered() -> None:
    assert ALERT.async_phones(_World().hass) == {
        "mobile_app_a": "a", "mobile_app_b_c": "b c"}


if __name__ == "__main__":
    stubs.run_tests(globals(), "offline alert")

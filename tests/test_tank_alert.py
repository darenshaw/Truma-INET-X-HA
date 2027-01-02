#!/usr/bin/env python3
"""Offline checks for the phone alert about the water tanks.

What it pins:

1. a level has to hold for five minutes, so water moving about sends nothing,
2. one message per tank, and the next only after it was filled or emptied,
3. a restart does not send it again,
4. nothing is sent with no phone chosen, while the panel is away, or for a
   value that is not a level; after a drop the level has to hold afresh,
5. the level set in the options is read live.

Run: ``python3 tests/test_tank_alert.py``
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stubs  # noqa: E402

stubs.install_homeassistant()


class _Store:
    saved: dict = {}

    def __init__(self, *_a) -> None:
        pass

    async def async_load(self):
        return json.loads(json.dumps(_Store.saved)) or None

    def async_delay_save(self, data, _delay) -> None:
        _Store.saved = json.loads(json.dumps(data()))


stubs.mod("homeassistant.helpers.storage", Store=_Store)
stubs.mod("homeassistant.helpers.event", async_track_time_interval=lambda *_a: lambda: None)
BUS = stubs.load("bus")
stubs.load("const")
stubs.load("offline_alert")
TANK = stubs.load("tank_alert")
BOARD = 0x0405


class _Van:
    def __init__(self, language="en", phones=("mobile_app_a",), fresh=100, grey=0) -> None:
        _Store.saved = {}
        self.now, self.sent, self._tasks = 0.0, [], []
        self.options = {"tank_alert_phones": list(phones)}
        self.bus = BUS.Bus()
        self.bus.connected = True
        self.level(fresh=fresh, grey=grey)

        async def _call(_domain, _name, data, blocking):
            self.sent.append((data["title"], data["message"]))

        self.hass = NS(
            loop=NS(time=lambda: self.now), config=NS(language=language),
            services=NS(has_service=lambda *_a: True, async_call=_call),
            async_create_task=self._tasks.append)
        self.restart()

    def restart(self) -> None:
        self.alert = TANK.TankAlert(
            self.hass, NS(entry_id="e", title="Van", options=self.options), NS(data=self.bus))
        asyncio.run(self.alert.async_start())

    def level(self, fresh=None, grey=None) -> None:
        if fresh is not None:
            self.bus.update("FreshWater", "Level", fresh, BOARD)
        if grey is not None:
            self.bus.update("GreyWater", "Level", grey, BOARD)

    def wait(self, minutes: float) -> None:
        for _ in range(int(minutes * 2)):
            self.now += 30
            asyncio.run(self.alert._async_tick())
            while self._tasks:
                asyncio.run(self._tasks.pop(0))


def test_moving_water_is_quiet() -> None:
    van = _Van()
    for _ in range(10):
        van.level(fresh=25, grey=75)
        van.wait(4)
        van.level(fresh=50, grey=50)
        van.wait(1)
    assert van.sent == [], van.sent


def test_one_message_until_it_is_filled() -> None:
    van = _Van()
    van.level(fresh=25)
    van.wait(60)
    van.level(fresh=0)
    van.wait(60)
    assert van.sent == [("Fresh water is low", "Van: fresh water is at 25%.")], van.sent
    van.level(fresh=100)
    van.wait(10)
    van.level(fresh=25)
    van.wait(10)
    assert len(van.sent) == 2, van.sent


def test_a_splash_does_not_rearm_it() -> None:
    van = _Van(fresh=25)
    van.wait(10)
    for _ in range(5):
        van.level(fresh=50)
        van.wait(2)
        van.level(fresh=25)
        van.wait(10)
    assert len(van.sent) == 1, van.sent


def test_grey_water_and_languages() -> None:
    for language, word in (("en", "Grey"), ("de-AT", "Grau"), ("fr", "grises"),
                           ("nl", "Vuil"), ("sv", "Grey")):
        van = _Van(language=language, grey=75)
        van.wait(10)
        assert len(van.sent) == 1 and word in van.sent[0][0], (language, van.sent)
        assert "75" in van.sent[0][1]


def test_a_restart_does_not_repeat_it() -> None:
    van = _Van(grey=100)
    van.wait(10)
    van.restart()
    van.wait(30)
    assert len(van.sent) == 1, van.sent


def test_what_sends_nothing() -> None:
    van = _Van(phones=(), fresh=0, grey=100)
    van.wait(30)
    assert van.sent == []
    van.options["tank_alert_phones"] = ["mobile_app_a"]
    van.bus.connected = False
    van.wait(30)
    assert van.sent == [], "an old reading while the panel is away"
    van.bus.connected = True
    van.wait(4)
    assert van.sent == [], "the level has to hold afresh after a drop"
    van.wait(2)
    assert len(van.sent) == 2
    odd = _Van()
    odd.level(fresh="?", grey=True)
    odd.wait(30)
    assert odd.sent == []


def test_levels_are_read_live_and_the_limits_rearm() -> None:
    van = _Van(fresh=50)
    van.wait(10)
    assert van.sent == []
    van.options["fresh_water_alert_level"] = 95
    van.wait(10)
    assert len(van.sent) == 1
    van.level(fresh=100)
    van.wait(60)
    van.level(fresh=75)
    van.wait(10)
    assert len(van.sent) == 2, van.sent


if __name__ == "__main__":
    stubs.run_tests(globals(), "tank alert")

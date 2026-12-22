#!/usr/bin/env python3
"""Offline checks for ``timers.py``: what a timer actually sends, and when.

Home Assistant is stubbed (see stubs.py) and the real ``timers.py`` runs
against a fake hass that records every service call. What it pins:

1. the start sends priority, gas, electric, then heating and water -- once,
2. a minute later nothing is sent again (the load monitor is left alone),
3. the end switches off only heating and water, never the energy settings,
4. an unconfirmed overlap saves nothing and lists the clash; confirmed, it saves,
5. switching a running timer off ends its run; deleting one removes its switch,
6. after a restart inside a run nothing is sent, but the end still switches off,
7. no more than ten timers,
8. heating ending while another timer runs the hot water puts the water back
   on, because an Alde switches it off along with room climate.
9. the master switch: off ends every run and starts nothing; back on starts
   nothing mid-period, each timer next runs at its own start, and each
   timer's own on/off is kept,
10. paused survives a restart, and nothing is taken as running,
11. the switch platform gets one master switch, once, and it and every
    timer's switch sit on the Timers (HA) device, not the panel.
12. the set_timer / delete_timer actions: a new timer from a few fields and
    the card's defaults, a change by name that touches only what is given,
    overlaps refused unless allowed, and clear errors for unknown or
    duplicate names.
13. timers saved while the heater had no gas switch leave gas alone once it has
    one, until gas is set in them, and that survives a restart,
14. gas is switched off only after the electric level is set.

Run: ``python3 tests/test_timer_manager.py``
"""

from __future__ import annotations

import asyncio
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent))
import stubs  # noqa: E402

stubs.install_homeassistant()

NOW = {"t": datetime(2026, 12, 14, 6, 0)}  # a Monday
STORED: dict = {}


class Store:
    def __init__(self, hass, version, key):
        self.key = key

    async def async_load(self):
        return STORED.get(self.key)

    async def async_save(self, data):
        STORED[self.key] = data


class Registry:
    def __init__(self, items):
        self.items = items
        self.removed = []

    def async_get_entity_id(self, domain, platform, unique_id):
        return next((i.entity_id for i in self.items if i.unique_id == unique_id), None)

    def async_remove(self, entity_id):
        self.removed.append(entity_id)


ENTITIES = [
    SimpleNamespace(domain="climate", entity_id="climate.alde", unique_id="P_0404_room_climate"),
    SimpleNamespace(domain="switch", entity_id="switch.hot_water", unique_id="P_0404_WaterHeating.Active_switch"),
    SimpleNamespace(domain="select", entity_id="select.prio", unique_id="P_0404_EnergySrc.EnergySourcePrio_select"),
    SimpleNamespace(domain="select", entity_id="select.electric", unique_id="P_0404_EnergySrc.ElectricLevel_select"),
    SimpleNamespace(domain="switch", entity_id="switch.gas", unique_id="P_0404_EnergySrc.GasLevel_switch"),
]
REGISTRY = Registry(ENTITIES)

stubs.mod("homeassistant.helpers.storage", Store=Store)
stubs.mod("homeassistant.helpers.entity_registry",
          async_get=lambda hass: REGISTRY,
          async_entries_for_config_entry=lambda reg, entry_id: reg.items)
stubs.mod("homeassistant.util.dt", now=lambda: NOW["t"], as_local=lambda d: d)
sys.modules["homeassistant.util"].dt = sys.modules["homeassistant.util.dt"]
stubs.mod("truma_pkg.truma.const", DEV_PANEL=0x0101)
stubs.mod("truma_pkg.const", DOMAIN="truma_inetx",
          LOGGER=SimpleNamespace(info=lambda *a: None, warning=lambda *a: None))
stubs.load("timer_logic")
TIMERS = stubs.load("timers")


LIVE = {"switch.hot_water": "off"}


class States:
    def get(self, entity_id):
        attrs = {
            "select.prio": {"options": ["Electric", "Gas"]},
            "select.electric": {"options": ["off", "1 kW", "2 kW", "3 kW"]},
            "climate.alde": {"min_temp": 5, "max_temp": 30},
        }.get(entity_id, {})
        return SimpleNamespace(attributes=attrs, state=LIVE.get(entity_id, "unknown"))


def make():
    calls = []

    async def async_call(domain, service, data, blocking=False):
        # The Alde: room climate off takes the hot water with it.
        if domain == "climate" and data.get("hvac_mode") == "off":
            LIVE["switch.hot_water"] = "off"
        if data.get("entity_id") == "switch.hot_water":
            LIVE["switch.hot_water"] = "on" if service == "turn_on" else "off"
        calls.append((f"{domain}.{service}", data.get("entity_id"),
                      data.get("option") or data.get("hvac_mode") or data.get("temperature")))

    hass = SimpleNamespace(services=SimpleNamespace(async_call=async_call), states=States(), data={})
    coordinator = SimpleNamespace(unique_id="P", device_info=lambda addr: {},
                                  ha_timers_device_info=lambda: {"name": "Timers (HA)"})
    return TIMERS.TimerManager(hass, "entry1", coordinator), calls


def timer(name, mode, start, end, **kw):
    return {"name": name, "mode": mode, "start": start, "end": end, "days": [True] * 7,
            "temperature": kw.get("temperature", 21), "priority": kw.get("priority", "Gas"),
            "electric": kw.get("electric", "2 kW"), "gas": kw.get("gas", True)}


async def tick(manager, hh, mm):
    NOW["t"] = datetime(2026, 12, 14, hh, mm)
    await manager._async_tick(NOW["t"])


def test_start_once_end_off():
    async def run():
        STORED.clear()
        NOW["t"] = datetime(2026, 12, 14, 5, 0)
        m, calls = make()
        await m.async_start()
        assert (await m.async_save_timer(timer("Morning", "both", "06:30", "08:00"), False))["saved"]
        await tick(m, 6, 30)
        assert calls == [
            ("select.select_option", "select.prio", "Gas"),
            ("switch.turn_on", "switch.gas", None),
            ("select.select_option", "select.electric", "2 kW"),
            ("climate.set_hvac_mode", "climate.alde", "heat"),
            ("climate.set_temperature", "climate.alde", 21.0),
            ("switch.turn_on", "switch.hot_water", None),
        ], calls
        calls.clear()
        await tick(m, 6, 31)
        await tick(m, 7, 45)
        assert calls == [], "settings re-sent mid-run would fight the load monitor"
        await tick(m, 8, 0)
        assert calls == [
            ("climate.set_hvac_mode", "climate.alde", "off"),
            ("switch.turn_off", "switch.hot_water", None),
        ], calls

    asyncio.run(run())


def test_overlap_needs_confirming():
    async def run():
        STORED.clear()
        m, _ = make()
        await m.async_start()
        await m.async_save_timer(timer("A", "heating", "06:00", "08:00"), False)
        result = await m.async_save_timer(timer("B", "heating", "07:00", "09:00"), False)
        assert not result["saved"] and [c["name"] for c in result["conflicts"]] == ["A"]
        assert len(m.timers) == 1
        assert (await m.async_save_timer(timer("B", "heating", "07:00", "09:00"), True))["saved"]
        result = await m.async_save_timer(timer("C", "water", "07:00", "09:00"), False)
        assert result["saved"], "water against heating is no overlap"

    asyncio.run(run())


def test_switch_off_mid_run_and_delete():
    async def run():
        STORED.clear()
        NOW["t"] = datetime(2026, 12, 14, 5, 0)
        m, calls = make()
        await m.async_start()
        saved = await m.async_save_timer(timer("W", "water", "06:00", "07:00"), False)
        tid = saved["timer"]["id"]
        await tick(m, 6, 0)
        calls.clear()
        await m.async_set_enabled(tid, False)
        assert calls == [("switch.turn_off", "switch.hot_water", None)]
        REGISTRY.items.append(SimpleNamespace(domain="switch", entity_id="switch.timer_w",
                                              unique_id=m.switch_unique_id(tid)))
        assert await m.async_delete_timer(tid)
        assert REGISTRY.removed == ["switch.timer_w"] and m.timers == []
        REGISTRY.items.pop()

    asyncio.run(run())


def test_restart_mid_run_sends_nothing_but_still_ends():
    async def run():
        STORED.clear()
        NOW["t"] = datetime(2026, 12, 14, 5, 0)
        m, _ = make()
        await m.async_start()
        await m.async_save_timer(timer("H", "heating", "06:00", "08:00"), False)
        NOW["t"] = datetime(2026, 12, 14, 7, 0)
        again, calls = make()
        await again.async_start()
        assert calls == [] and list(again.owners) == ["heating"]
        await tick(again, 8, 0)
        assert calls == [("climate.set_hvac_mode", "climate.alde", "off")]

    asyncio.run(run())


def test_ten_at_most():
    async def run():
        STORED.clear()
        m, _ = make()
        await m.async_start()
        for i in range(10):
            hh = f"{i:02d}"
            assert (await m.async_save_timer(timer(f"T{i}", "heating", f"{hh}:00", f"{hh}:30"), False))["saved"]
        result = await m.async_save_timer(timer("T10", "heating", "11:00", "11:30"), False)
        assert not result["saved"] and "10" in result["error"]

    asyncio.run(run())


def test_heating_end_keeps_another_timers_water_on():
    async def run():
        STORED.clear()
        LIVE["switch.hot_water"] = "off"
        TIMERS.WATER_SETTLE_SECONDS = 0
        NOW["t"] = datetime(2026, 12, 14, 5, 0)
        m, calls = make()
        await m.async_start()
        await m.async_save_timer(timer("H", "heating", "06:00", "07:00"), False)
        await m.async_save_timer(timer("W", "water", "06:30", "07:30"), False)
        await tick(m, 6, 0)
        await tick(m, 6, 30)
        calls.clear()
        await tick(m, 7, 0)
        assert calls == [
            ("climate.set_hvac_mode", "climate.alde", "off"),
            ("switch.turn_on", "switch.hot_water", None),
        ], calls
        assert LIVE["switch.hot_water"] == "on"
        calls.clear()
        await tick(m, 7, 30)
        assert calls == [("switch.turn_off", "switch.hot_water", None)], calls

    asyncio.run(run())


def test_heating_end_leaves_water_off_if_it_was_off():
    async def run():
        STORED.clear()
        LIVE["switch.hot_water"] = "off"
        TIMERS.WATER_SETTLE_SECONDS = 0
        NOW["t"] = datetime(2026, 12, 14, 5, 0)
        m, calls = make()
        await m.async_start()
        await m.async_save_timer(timer("H", "heating", "06:00", "07:00"), False)
        await tick(m, 6, 0)
        calls.clear()
        await tick(m, 7, 0)
        assert calls == [("climate.set_hvac_mode", "climate.alde", "off")], calls

    asyncio.run(run())


def test_master_off_ends_runs_and_starts_nothing():
    async def run():
        STORED.clear()
        NOW["t"] = datetime(2026, 12, 14, 5, 0)
        m, calls = make()
        await m.async_start()
        await m.async_save_timer(timer("W", "water", "06:00", "07:00"), False)
        off = (await m.async_save_timer(timer("H", "heating", "08:00", "09:00"), False))["timer"]
        await m.async_set_enabled(off["id"], False)
        await tick(m, 6, 0)
        calls.clear()

        assert await m.async_set_all_enabled(False)
        assert calls == [("switch.turn_off", "switch.hot_water", None)], calls
        assert m.owners == {} and m.as_dict()["all_enabled"] is False
        assert not await m.async_set_all_enabled(False), "already off is no change"

        calls.clear()
        await tick(m, 6, 0)
        await tick(m, 7, 0)
        assert calls == [], "a paused timer must neither start nor end"

        # Back on mid-period: nothing is sent until the next start.
        NOW["t"] = datetime(2026, 12, 14, 6, 30)
        assert await m.async_set_all_enabled(True)
        await tick(m, 6, 31)
        assert calls == [] and m.owners == {}
        await tick(m, 7, 0)
        assert calls == [], "the run it never started is not ended"

        # Next day's start runs as normal; the timer that was off stays off.
        NOW["t"] = datetime(2026, 12, 15, 6, 0)
        await m._async_tick(NOW["t"])
        assert ("switch.turn_on", "switch.hot_water", None) in calls
        assert m.get(off["id"])["enabled"] is False
        LIVE["switch.hot_water"] = "off"  # leave the van as the other tests expect

    asyncio.run(run())


def test_paused_survives_restart():
    async def run():
        STORED.clear()
        NOW["t"] = datetime(2026, 12, 14, 5, 0)
        m, _ = make()
        await m.async_start()
        await m.async_save_timer(timer("H", "heating", "06:00", "08:00"), False)
        await m.async_set_all_enabled(False)

        NOW["t"] = datetime(2026, 12, 14, 7, 0)
        again, calls = make()
        await again.async_start()
        assert again.paused and again.owners == {}
        await tick(again, 8, 0)
        assert calls == []

    asyncio.run(run())


def test_one_master_switch():
    async def run():
        STORED.clear()
        m, _ = make()
        await m.async_start()
        added = []
        m.attach_switch_platform(added.extend)
        m.attach_switch_platform(added.extend)
        masters = [e for e in added if isinstance(e, TIMERS.TimersMasterSwitch)]
        assert len(masters) == 1
        assert masters[0]._attr_unique_id == "P_timers_all"
        assert masters[0].is_on is True
        assert masters[0]._attr_device_info == {"name": "Timers (HA)"}, "master belongs on Timers (HA)"
        await m.async_save_timer(timer("W", "water", "06:00", "07:00"), False)
        per_timer = [e for e in added if isinstance(e, TIMERS.TimerSwitch)]
        assert per_timer and all(e._attr_device_info == {"name": "Timers (HA)"} for e in per_timer)
        await masters[0].async_turn_off()
        assert masters[0].is_on is False and m.paused

    asyncio.run(run())



def test_actions_set_change_and_delete():
    async def run():
        STORED.clear()
        NOW["t"] = datetime(2026, 12, 14, 5, 0)
        m, calls = make()
        await m.async_start()
        TimerError = TIMERS.logic.TimerError

        new = await m.async_action_set({"name": "Morning", "start": "06:30:00", "end": "07:30:00",
                                        "days": ["mon", "fri"], "temperature": 20})
        assert (new["start"], new["end"], new["mode"]) == ("06:30", "07:30", "heating")
        assert new["days"] == [True, False, False, False, True, False, False]
        assert (new["priority"], new["electric"], new["gas"], new["enabled"]) == ("Gas", "1 kW", True, True)

        changed = await m.async_action_set({"timer": "morning", "temperature": 22.5})
        assert changed["id"] == new["id"] and changed["temperature"] == 22.5
        assert changed["start"] == "06:30" and changed["days"] == new["days"], "untouched fields keep"

        for bad, words in (({"timer": "Nope", "temperature": 20}, "No timer"),
                           ({"name": "Morning"}, "already a timer"),
                           ({"name": "Clash", "start": "07:00", "end": "08:00", "days": ["mon"]}, "Overlaps Morning")):
            try:
                await m.async_action_set(bad)
            except TimerError as err:
                assert words in str(err), str(err)
            else:
                raise AssertionError(f"{bad} was accepted")
        assert len(m.timers) == 1, "a refused action saves nothing"

        await m.async_action_set({"name": "Clash", "start": "07:00", "end": "08:00", "days": ["mon"],
                                  "allow_overlap": True})
        assert len(m.timers) == 2

        gone = await m.async_action_delete("Clash")
        assert gone["name"] == "Clash" and [t["name"] for t in m.timers] == ["Morning"]
        try:
            await m.async_action_delete("Clash")
        except TimerError:
            pass
        else:
            raise AssertionError("deleting twice should say there is no such timer")
        assert calls == [], "setting up timers sends nothing to the van"

    asyncio.run(run())

def test_timers_from_before_the_gas_switch_leave_gas_alone():
    async def run():
        STORED.clear()
        gas = next(e for e in ENTITIES if e.entity_id == "switch.gas")
        NOW["t"] = datetime(2026, 12, 14, 5, 0)
        # As 3.8.0b1 stored it on a Combi: gas "on", which nobody chose.
        old = dict(timer("Old", "heating", "06:00", "07:00"), id="old", enabled=True)
        store = make()[0]._store
        await store.async_save({"timers": [old], "paused": False})
        REGISTRY.items = [e for e in ENTITIES if e is not gas]
        try:
            m, _ = make()
            await m.async_start()
            assert m.timers[0]["gas"] is None
            result = await m.async_save_timer(timer("New", "heating", "08:00", "09:00"), False)
            assert result["timer"]["gas"] is None, "no switch, so nothing was chosen"
        finally:
            REGISTRY.items = ENTITIES

        # The switch exists now, and Home Assistant has restarted.
        m, calls = make()
        await m.async_start()
        await tick(m, 6, 0)
        assert calls and not [c for c in calls if c[1] == "switch.gas"], calls
        await tick(m, 7, 0)
        calls.clear()

        await m.async_action_set({"timer": "Old", "temperature": 20})
        assert m.find("Old")["gas"] is None, "an unrelated change must not set gas"
        await m.async_action_set({"timer": "Old", "gas": True})
        await tick(m, 6, 0)
        assert ("switch.turn_on", "switch.gas", None) in calls, calls

    asyncio.run(run())


def test_gas_goes_off_after_electric_is_set():
    async def run():
        STORED.clear()
        NOW["t"] = datetime(2026, 12, 14, 5, 0)
        m, calls = make()
        await m.async_start()
        await m.async_save_timer(timer("E", "heating", "06:00", "07:00", gas=False), False)
        await tick(m, 6, 0)
        assert calls[1:3] == [
            ("select.select_option", "select.electric", "2 kW"),
            ("switch.turn_off", "switch.gas", None),
        ], calls

    asyncio.run(run())


if __name__ == "__main__":
    stubs.run_tests(globals(), "timer manager")

"""Home Assistant timers for the Alde: storage, the minute tick and the API.

The rules themselves are in ``timer_logic.py``. This module keeps the timers
in Home Assistant's own storage, runs them off a once-a-minute tick, drives
the integration's own entities through their services -- the same path a tap
on a card takes -- and gives the timers card a websocket API.

Why services and not bus writes: the entities already know how to write each
parameter to the device that owns it, and going through them means a timer
does exactly what a person would, no more.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import timer_logic as logic
from .const import DOMAIN, LOGGER

STORAGE_VERSION = 1
# How long to let the panel echo room climate off before checking hot water.
WATER_SETTLE_SECONDS = 3

# What a timer drives, found by the end of each entity's unique_id so nothing
# depends on the names Home Assistant gave them.
_ROLES = {
    "climate": ("climate", "_room_climate"),
    "water": ("switch", "_WaterHeating.Active_switch"),
    "priority": ("select", "_EnergySrc.EnergySourcePrio_select"),
    "electric": ("select", "_EnergySrc.ElectricLevel_select"),
    "gas": ("switch", "_EnergySrc.GasLevel_switch"),
}


class TimerManager:
    """The timers of one config entry."""

    def __init__(self, hass: HomeAssistant, entry_id: str, coordinator: Any) -> None:
        """Set up empty; ``async_start`` loads and arms."""
        self.hass = hass
        self.entry_id = entry_id
        self.coordinator = coordinator
        self._store: Store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.timers.{entry_id}")
        self.timers: list[dict[str, Any]] = []
        # The master switch: paused, no timer starts and none is running.
        self.paused = False
        self.owners: dict[str, str] = {}
        self.last_run: dict[str, dict[str, Any]] = {}
        self._unsub_tick: Callable[[], None] | None = None
        self._listeners: list[Callable[[], None]] = []
        self._add_switches: Callable[[list[SwitchEntity]], None] | None = None
        self._switch_ids: set[str] = set()
        self._master_added = False

    # -- lifecycle -------------------------------------------------------

    async def async_start(self) -> None:
        """Load the timers and start the tick, without sending anything.

        Timers already inside their period are taken as running so that their
        end still switches off, but nothing is re-sent: the load monitor or a
        hand may have changed things since, and those changes stand.
        """
        data = await self._store.async_load() or {}
        self.timers = [t for t in data.get("timers", []) if isinstance(t, dict)]
        self.paused = bool(data.get("paused", False))
        if self.entity_ids()["gas"] is None and any(
            t.get("gas") is not None for t in self.timers
        ):
            # Saved before this heater had a gas switch -- a Combi's gas was a
            # read-only sensor until 3.8.0b2 -- so the "on" in them is a
            # default nobody chose. This runs before the switch platform is
            # set up, so the old timers are settled before the switch exists,
            # and saved so that the next start does not take them as chosen.
            for timer in self.timers:
                timer["gas"] = None
            await self._store.async_save({"timers": self.timers, "paused": self.paused})
        now = dt_util.now()
        self.owners = (
            {} if self.paused
            else logic.owners_at(self.timers, now.weekday(), now.hour * 60 + now.minute)
        )
        if self.owners:
            LOGGER.info("Truma timers: running after start-up, not re-sent: %s", self.owners)
        self._unsub_tick = async_track_time_change(self.hass, self._async_tick, second=0)

    @callback
    def async_stop(self) -> None:
        """Stop the tick."""
        if self._unsub_tick:
            self._unsub_tick()
            self._unsub_tick = None

    async def _async_save(self) -> None:
        await self._store.async_save({"timers": self.timers, "paused": self.paused})
        for listener in list(self._listeners):
            listener()

    @callback
    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Be told when anything changes."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    # -- entities ----------------------------------------------------------

    def entity_ids(self) -> dict[str, str | None]:
        """The entity behind each role, or None where the vehicle has none."""
        registry = er.async_get(self.hass)
        found: dict[str, str | None] = dict.fromkeys(_ROLES)
        for item in er.async_entries_for_config_entry(registry, self.entry_id):
            for role, (domain, suffix) in _ROLES.items():
                if found[role] is None and item.domain == domain and item.unique_id.endswith(suffix):
                    found[role] = item.entity_id
        return found

    def options(self) -> dict[str, Any]:
        """The choices the card offers, read off the live entities."""
        ids = self.entity_ids()

        def opts(role: str, fallback: tuple[str, ...]) -> list[str]:
            state = self.hass.states.get(ids[role]) if ids[role] else None
            values = state.attributes.get("options") if state else None
            return list(values) if values else list(fallback)

        climate = self.hass.states.get(ids["climate"]) if ids["climate"] else None
        return {
            "priority": opts("priority", logic.PRIORITIES),
            "electric": opts("electric", logic.ELECTRIC_LEVELS),
            "temp_min": float(climate.attributes.get("min_temp", logic.TEMP_MIN)) if climate else logic.TEMP_MIN,
            "temp_max": float(climate.attributes.get("max_temp", logic.TEMP_MAX)) if climate else logic.TEMP_MAX,
            "has_gas": ids["gas"] is not None,
            "missing": [role for role, entity_id in ids.items() if entity_id is None],
        }

    @callback
    def attach_switch_platform(self, add: Callable[[list[SwitchEntity]], None]) -> None:
        """Called by the switch platform: one on/off switch per timer."""
        self._add_switches = add
        if not self._master_added:
            self._master_added = True
            add([TimersMasterSwitch(self)])
        self._add_missing_switches()

    @callback
    def _add_missing_switches(self) -> None:
        if self._add_switches is None:
            return
        new = [t for t in self.timers if t["id"] not in self._switch_ids]
        if new:
            self._switch_ids.update(t["id"] for t in new)
            self._add_switches([TimerSwitch(self, t["id"]) for t in new])

    def master_unique_id(self) -> str:
        """The unique_id of the switch that pauses every timer."""
        return f"{self.coordinator.unique_id}_timers_all"

    def switch_unique_id(self, timer_id: str) -> str:
        """The unique_id of a timer's switch."""
        return f"{self.coordinator.unique_id}_timer_{timer_id}"

    # -- editing -----------------------------------------------------------

    def get(self, timer_id: str) -> dict[str, Any] | None:
        """One timer by id."""
        return next((t for t in self.timers if t["id"] == timer_id), None)

    def find(self, ref: str) -> dict[str, Any] | None:
        """One timer by id, or by name ignoring case -- what an action names."""
        ref = str(ref).strip()
        return self.get(ref) or next(
            (t for t in self.timers if t["name"].casefold() == ref.casefold()), None
        )

    # -- actions (truma_inetx.set_timer / delete_timer) ---------------------

    def _new_timer_defaults(self) -> dict[str, Any]:
        """What a new timer starts from: the card's own defaults."""
        opts = self.options()
        return {
            "start": "07:00",
            "end": "08:00",
            "days": [True] * 7,
            "mode": logic.HEATING,
            "temperature": 21,
            "priority": "Gas" if "Gas" in opts["priority"] else opts["priority"][0],
            "electric": "1 kW" if "1 kW" in opts["electric"] else opts["electric"][0],
            "gas": True,
            "enabled": True,
        }

    async def async_action_set(self, data: dict[str, Any]) -> dict[str, Any]:
        """Add a timer, or change one named by ``timer``. ``TimerError`` if not.

        Only the fields given change; the rest keep their value (or, for a new
        timer, the card's defaults). An overlap is refused unless
        ``allow_overlap`` is set, the same rule as the card's confirm step.
        """
        ref = data.get("timer")
        existing = self.find(ref) if ref else None
        if ref and existing is None:
            raise logic.TimerError(f"No timer called {ref!r}")
        if existing is None:
            name = str(data.get("name") or "").strip()
            if name and self.find(name):
                raise logic.TimerError(
                    f"There is already a timer called {name!r}; name it in 'timer' to change it"
                )
        raw = dict(existing) if existing else self._new_timer_defaults()
        for key in ("name", "mode", "temperature", "priority", "electric", "gas", "enabled"):
            if key in data:
                raw[key] = data[key]
        for key in ("start", "end"):
            if key in data:
                raw[key] = str(data[key])[:5]  # a time selector sends HH:MM:SS
        if "days" in data:
            raw["days"] = [day in data["days"] for day in logic.DAYS]
        result = await self.async_save_timer(raw, bool(data.get("allow_overlap", False)))
        if result.get("conflicts"):
            names = ", ".join(f"{c['name']} ({c['start']}-{c['end']})" for c in result["conflicts"])
            raise logic.TimerError(f"Overlaps {names}; set allow_overlap to save it anyway")
        if not result.get("saved"):
            raise logic.TimerError(result.get("error") or "Not saved")
        return result["timer"]

    async def async_action_delete(self, ref: str) -> dict[str, Any]:
        """Delete the timer ``ref`` names. ``TimerError`` if there is none."""
        timer = self.find(ref)
        if timer is None:
            raise logic.TimerError(f"No timer called {ref!r}")
        await self.async_delete_timer(timer["id"])
        return timer

    async def async_save_timer(self, raw: dict[str, Any], confirm_overlap: bool) -> dict[str, Any]:
        """Add or change a timer.

        Unconfirmed, an overlap comes back as a list for the card to show in
        red and nothing is saved; confirmed, it is saved and the later start
        takes the shared function over.
        """
        opts = self.options()
        try:
            timer = logic.normalise(
                raw,
                priorities=opts["priority"],
                electric_levels=opts["electric"],
                temp_min=opts["temp_min"],
                temp_max=opts["temp_max"],
            )
        except logic.TimerError as err:
            return {"saved": False, "error": str(err)}
        if not opts["has_gas"]:
            timer["gas"] = None
        existing = self.get(timer["id"])
        if existing is None and len(self.timers) >= logic.MAX_TIMERS:
            return {"saved": False, "error": f"You can have up to {logic.MAX_TIMERS} timers"}
        if existing is not None:
            timer["enabled"] = raw.get("enabled", existing["enabled"])
        clashes = logic.conflicts(timer, self.timers)
        if clashes and not confirm_overlap:
            return {"saved": False, "conflicts": clashes}
        if existing is None:
            self.timers.append(timer)
        else:
            self.timers[self.timers.index(existing)] = timer
        await self._async_save()
        self._add_missing_switches()
        return {"saved": True, "timer": timer}

    async def async_delete_timer(self, timer_id: str) -> bool:
        """Delete a timer, its switch with it. A running one ends first."""
        timer = self.get(timer_id)
        if timer is None:
            return False
        await self._async_end_now(timer)
        self.timers.remove(timer)
        self.last_run.pop(timer_id, None)
        registry = er.async_get(self.hass)
        entity_id = registry.async_get_entity_id("switch", DOMAIN, self.switch_unique_id(timer_id))
        if entity_id:
            registry.async_remove(entity_id)
        self._switch_ids.discard(timer_id)
        await self._async_save()
        return True

    async def async_set_enabled(self, timer_id: str, enabled: bool) -> bool:
        """Turn a timer on or off. Off during its run ends the run now."""
        timer = self.get(timer_id)
        if timer is None:
            return False
        if not enabled:
            await self._async_end_now(timer)
        timer["enabled"] = enabled
        await self._async_save()
        return True

    async def async_set_all_enabled(self, enabled: bool) -> bool:
        """The master switch. Off ends every run now and starts nothing.

        Back on, nothing is started mid-period: each timer next runs at its
        own start time, the same "send once, at the start" rule as ever.
        Each timer keeps its own on/off, so turning this back on brings back
        exactly the timers that were on before.
        """
        if enabled == (not self.paused):
            return False
        if not enabled:
            for timer_id in sorted(set(self.owners.values())):
                timer = self.get(timer_id)
                if timer:
                    await self._async_end_now(timer)
            self.owners = {}
        self.paused = not enabled
        await self._async_save()
        return True

    async def _async_end_now(self, timer: dict[str, Any]) -> None:
        owned = sorted(f for f, owner in self.owners.items() if owner == timer["id"])
        for function in owned:
            del self.owners[function]
        if owned:
            await self._async_switch_off(timer, owned)

    # -- running -----------------------------------------------------------

    async def _async_tick(self, now: datetime) -> None:
        if self.paused:
            return
        now = dt_util.as_local(now)
        minute = now.hour * 60 + now.minute
        to_start, to_stop, self.owners = logic.plan_minute(
            self.timers, self.owners, now.weekday(), minute
        )
        for timer_id, functions in to_stop.items():
            timer = self.get(timer_id)
            if timer:
                await self._async_switch_off(timer, functions)
        for timer_id in to_start:
            timer = self.get(timer_id)
            if timer:
                await self._async_switch_on(timer)
        if to_start or to_stop:
            for listener in list(self._listeners):
                listener()

    async def _async_call(self, errors: list[str], domain: str, service: str, data: dict[str, Any]) -> None:
        try:
            await self.hass.services.async_call(domain, service, data, blocking=True)
        except Exception as err:  # noqa: BLE001 -- recorded and shown, never fatal to the tick
            LOGGER.warning("Truma timer: %s.%s %s failed: %s", domain, service, data, err)
            errors.append(f"{domain}.{service}: {err}")

    async def _async_switch_on(self, timer: dict[str, Any]) -> None:
        """Send the timer's settings, once."""
        ids = self.entity_ids()
        errors: list[str] = []
        functions = logic.FUNCTIONS[timer["mode"]]
        if ids["priority"]:
            await self._async_call(errors, "select", "select_option", {"entity_id": ids["priority"], "option": timer["priority"]})
        gas = timer.get("gas")
        if ids["gas"] and gas:
            await self._async_call(errors, "switch", "turn_on", {"entity_id": ids["gas"]})
        if ids["electric"]:
            await self._async_call(errors, "select", "select_option", {"entity_id": ids["electric"], "option": timer["electric"]})
        if ids["gas"] and gas is False:
            # Off only once electric is on: a Combi that is heating and loses
            # its last source switches gas back on by itself (#16).
            await self._async_call(errors, "switch", "turn_off", {"entity_id": ids["gas"]})
        if logic.HEATING in functions:
            if ids["climate"]:
                await self._async_call(errors, "climate", "set_hvac_mode", {"entity_id": ids["climate"], "hvac_mode": "heat"})
                await self._async_call(errors, "climate", "set_temperature", {"entity_id": ids["climate"], "temperature": timer["temperature"]})
            else:
                errors.append("No heating entity found")
        if logic.WATER in functions:
            if ids["water"]:
                await self._async_call(errors, "switch", "turn_on", {"entity_id": ids["water"]})
            else:
                errors.append("No hot water entity found")
        self._record(timer, "started", errors)

    async def _async_switch_off(self, timer: dict[str, Any], functions: list[str]) -> None:
        """Switch off what the timer still owns, and nothing else."""
        ids = self.entity_ids()
        errors: list[str] = []
        if logic.HEATING in functions and ids["climate"]:
            # On an Alde, room climate off takes the hot water off with it,
            # about 0.3 s later (measured 2026-12-14, Compact 3020 HE). Hot
            # water this timer is not ending -- another timer's, or switched
            # on by hand -- is put back once the panel has done that.
            water = self.hass.states.get(ids["water"]) if ids["water"] else None
            keep_water = (
                logic.WATER not in functions and water is not None and water.state == "on"
            )
            await self._async_call(errors, "climate", "set_hvac_mode", {"entity_id": ids["climate"], "hvac_mode": "off"})
            if keep_water:
                await asyncio.sleep(WATER_SETTLE_SECONDS)
                water = self.hass.states.get(ids["water"])
                if water is not None and water.state != "on":
                    await self._async_call(errors, "switch", "turn_on", {"entity_id": ids["water"]})
        if logic.WATER in functions and ids["water"]:
            await self._async_call(errors, "switch", "turn_off", {"entity_id": ids["water"]})
        self._record(timer, "ended", errors)

    def _record(self, timer: dict[str, Any], what: str, errors: list[str]) -> None:
        self.last_run[timer["id"]] = {
            "what": what,
            "at": dt_util.now().isoformat(timespec="minutes"),
            "errors": errors,
        }
        LOGGER.info("Truma timer %r %s%s", timer["name"], what, f" with errors: {errors}" if errors else "")

    # -- for the card ------------------------------------------------------

    def as_dict(self) -> dict[str, Any]:
        """Everything the card shows."""
        running = {}
        for function, timer_id in self.owners.items():
            running.setdefault(timer_id, []).append(function)
        return {
            "entry_id": self.entry_id,
            "max": logic.MAX_TIMERS,
            "all_enabled": not self.paused,
            "options": self.options(),
            "timers": [
                {
                    **t,
                    "running": sorted(running.get(t["id"], [])),
                    "last_run": self.last_run.get(t["id"]),
                }
                for t in self.timers
            ],
        }


class TimerSwitch(SwitchEntity):
    """A timer's on/off, so automations and the device page can see it."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_icon = "mdi:timer-outline"

    def __init__(self, manager: TimerManager, timer_id: str) -> None:
        """One switch for one timer."""
        self._manager = manager
        self._timer_id = timer_id
        self._attr_unique_id = manager.switch_unique_id(timer_id)
        self._attr_device_info = manager.coordinator.ha_timers_device_info()

    @property
    def _timer(self) -> dict[str, Any] | None:
        return self._manager.get(self._timer_id)

    @property
    def name(self) -> str:
        """The timer's own name."""
        timer = self._timer
        return f"Timer {timer['name']}" if timer else "Timer"

    @property
    def available(self) -> bool:
        """Gone once the timer is deleted."""
        return self._timer is not None

    @property
    def is_on(self) -> bool | None:
        """Whether the timer is armed."""
        timer = self._timer
        return timer["enabled"] if timer else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """What the timer does."""
        timer = self._timer
        if not timer:
            return {}
        days = [d for d, on in zip(logic.DAYS, timer["days"], strict=True) if on]
        return {
            "start": timer["start"],
            "end": timer["end"],
            "days": days,
            "mode": timer["mode"],
            "temperature": timer["temperature"],
            "priority": timer["priority"],
            "electric": timer["electric"],
            "gas": timer["gas"],
            "running": sorted(f for f, owner in self._manager.owners.items() if owner == self._timer_id),
        }

    async def async_added_to_hass(self) -> None:
        """Follow the manager."""
        self.async_on_remove(self._manager.add_listener(self.async_write_ha_state))

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Arm the timer."""
        await self._manager.async_set_enabled(self._timer_id, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disarm the timer, ending a run in progress."""
        await self._manager.async_set_enabled(self._timer_id, False)


class TimersMasterSwitch(SwitchEntity):
    """Every Home Assistant timer at once: off pauses them all.

    Off ends anything running and stops any timer starting; each timer keeps
    its own on/off, so on brings back exactly what was on before. Handy for
    an automation -- away, storage, or a frost guard of your own.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_icon = "mdi:timer-cog-outline"
    _attr_name = "All Home Assistant timers"

    def __init__(self, manager: TimerManager) -> None:
        """The one master switch of a config entry."""
        self._manager = manager
        self._attr_unique_id = manager.master_unique_id()
        self._attr_device_info = manager.coordinator.ha_timers_device_info()

    @property
    def is_on(self) -> bool:
        """On unless paused."""
        return not self._manager.paused

    async def async_added_to_hass(self) -> None:
        """Follow the manager."""
        self.async_on_remove(self._manager.add_listener(self.async_write_ha_state))

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Let the timers run again, each at its next start."""
        await self._manager.async_set_all_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Pause every timer, ending any run in progress."""
        await self._manager.async_set_all_enabled(False)


# -- actions -------------------------------------------------------------------

_SERVICES_REGISTERED = f"{DOMAIN}_timer_services_registered"
SERVICE_SET_TIMER = "set_timer"
SERVICE_DELETE_TIMER = "delete_timer"


@callback
def async_register_services(hass: HomeAssistant) -> None:
    """``truma_inetx.set_timer`` and ``delete_timer``: the card's edits as actions.

    For scripts, automations and voice -- set up a timer without the card.
    Registered once, whatever the number of entries; ``entry_id`` picks one
    where there are several.
    """
    if hass.data.get(_SERVICES_REGISTERED):
        return
    hass.data[_SERVICES_REGISTERED] = True
    from homeassistant.core import ServiceCall, SupportsResponse
    from homeassistant.exceptions import HomeAssistantError

    def manager_for(call: ServiceCall) -> TimerManager:
        manager = _manager(hass, call.data.get("entry_id"))
        if manager is None:
            raise HomeAssistantError("No Truma iNet X integration is loaded")
        return manager

    async def set_timer(call: ServiceCall) -> dict[str, Any]:
        try:
            timer = await manager_for(call).async_action_set(dict(call.data))
        except logic.TimerError as err:
            raise HomeAssistantError(str(err)) from err
        return {"timer": timer}

    async def delete_timer(call: ServiceCall) -> dict[str, Any]:
        try:
            timer = await manager_for(call).async_action_delete(call.data["timer"])
        except logic.TimerError as err:
            raise HomeAssistantError(str(err)) from err
        return {"deleted": timer["name"]}

    time = vol.Match(r"^\d{1,2}:\d{2}(:\d{2})?$")
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_TIMER,
        set_timer,
        schema=vol.Schema(
            {
                vol.Optional("entry_id"): str,
                vol.Optional("timer"): str,
                vol.Optional("name"): str,
                vol.Optional("mode"): vol.In(tuple(logic.FUNCTIONS)),
                vol.Optional("start"): time,
                vol.Optional("end"): time,
                vol.Optional("days"): [vol.In(logic.DAYS)],
                vol.Optional("temperature"): vol.Coerce(float),
                vol.Optional("priority"): str,
                vol.Optional("electric"): str,
                vol.Optional("gas"): bool,
                vol.Optional("enabled"): bool,
                vol.Optional("allow_overlap", default=False): bool,
            }
        ),
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_DELETE_TIMER,
        delete_timer,
        schema=vol.Schema({vol.Optional("entry_id"): str, vol.Required("timer"): str}),
        supports_response=SupportsResponse.OPTIONAL,
    )


# -- websocket API -------------------------------------------------------------

_REGISTERED = f"{DOMAIN}_timer_ws_registered"


def _manager(hass: HomeAssistant, entry_id: str | None) -> TimerManager | None:
    entries = [
        e for e in hass.config_entries.async_entries(DOMAIN)
        if getattr(e, "runtime_data", None) is not None and hasattr(e.runtime_data, "timers")
    ]
    if entry_id:
        entries = [e for e in entries if e.entry_id == entry_id]
    return entries[0].runtime_data.timers if entries else None


@callback
def async_register_websocket(hass: HomeAssistant) -> None:
    """Register the card's API once, whatever the number of entries."""
    if hass.data.get(_REGISTERED):
        return
    hass.data[_REGISTERED] = True
    for handler in (_ws_list, _ws_save, _ws_delete, _ws_enable, _ws_enable_all):
        websocket_api.async_register_command(hass, handler)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/timers/list", vol.Optional("entry_id"): str})
@websocket_api.async_response
async def _ws_list(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    manager = _manager(hass, msg.get("entry_id"))
    if manager is None:
        connection.send_error(msg["id"], "not_found", "No Truma iNet X integration is loaded")
        return
    connection.send_result(msg["id"], manager.as_dict())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/timers/save",
        vol.Optional("entry_id"): str,
        vol.Required("timer"): dict,
        vol.Optional("confirm_overlap", default=False): bool,
    }
)
@websocket_api.async_response
async def _ws_save(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    manager = _manager(hass, msg.get("entry_id"))
    if manager is None:
        connection.send_error(msg["id"], "not_found", "No Truma iNet X integration is loaded")
        return
    result = await manager.async_save_timer(msg["timer"], msg["confirm_overlap"])
    connection.send_result(msg["id"], {**result, "state": manager.as_dict()})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/timers/delete", vol.Optional("entry_id"): str, vol.Required("timer_id"): str}
)
@websocket_api.async_response
async def _ws_delete(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    manager = _manager(hass, msg.get("entry_id"))
    if manager is None:
        connection.send_error(msg["id"], "not_found", "No Truma iNet X integration is loaded")
        return
    deleted = await manager.async_delete_timer(msg["timer_id"])
    connection.send_result(msg["id"], {"deleted": deleted, "state": manager.as_dict()})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/timers/enable",
        vol.Optional("entry_id"): str,
        vol.Required("timer_id"): str,
        vol.Required("enabled"): bool,
    }
)
@websocket_api.async_response
async def _ws_enable(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    manager = _manager(hass, msg.get("entry_id"))
    if manager is None:
        connection.send_error(msg["id"], "not_found", "No Truma iNet X integration is loaded")
        return
    changed = await manager.async_set_enabled(msg["timer_id"], msg["enabled"])
    connection.send_result(msg["id"], {"changed": changed, "state": manager.as_dict()})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/timers/enable_all",
        vol.Optional("entry_id"): str,
        vol.Required("enabled"): bool,
    }
)
@websocket_api.async_response
async def _ws_enable_all(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    manager = _manager(hass, msg.get("entry_id"))
    if manager is None:
        connection.send_error(msg["id"], "not_found", "No Truma iNet X integration is loaded")
        return
    changed = await manager.async_set_all_enabled(msg["enabled"])
    connection.send_result(msg["id"], {"changed": changed, "state": manager.as_dict()})

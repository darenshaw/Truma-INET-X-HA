"""A message to chosen phones when fresh water runs low or grey water fills up.

One message when a tank reaches the level the owner set, and no more until it
has been filled or emptied past it again. Water moves about while driving, so a
level counts only once it has held for a few minutes.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant

from .const import DOMAIN, LOGGER
from .offline_alert import async_alert, texts_for

CONF_TANK_PHONES = "tank_alert_phones"
CONF_FRESH_BELOW = "fresh_water_alert_level"
CONF_GREY_ABOVE = "grey_water_alert_level"
DEFAULT_FRESH_BELOW = 25
DEFAULT_GREY_ABOVE = 75

FRESH, GREY = "FreshWater", "GreyWater"

STORAGE_VERSION = 1
_SAVE_DELAY = 1  # seconds
_TICK = timedelta(seconds=30)
# How long a level has to hold. The tanks are asked once a minute.
_HOLD = 300  # seconds
# How far past the set level a tank has to go before it can alert again, so one
# that hovers there sends one message.
_MARGIN = 5

_TEXTS = {
    "en": {
        "FreshWater_title": "Fresh water is low",
        "FreshWater": "{name}: fresh water is at {level}%.",
        "GreyWater_title": "Grey water is nearly full",
        "GreyWater": "{name}: grey water is at {level}%.",
    },
    "de": {
        "FreshWater_title": "Frischwasser ist fast leer",
        "FreshWater": "{name}: Frischwasser bei {level} %.",
        "GreyWater_title": "Grauwassertank ist fast voll",
        "GreyWater": "{name}: Grauwasser bei {level} %.",
    },
    "fr": {
        "FreshWater_title": "Niveau d'eau propre bas",
        "FreshWater": "{name} : eau propre à {level} %.",
        "GreyWater_title": "Eaux grises presque pleines",
        "GreyWater": "{name} : eaux grises à {level} %.",
    },
    "nl": {
        "FreshWater_title": "Schoon water is bijna op",
        "FreshWater": "{name}: schoon water staat op {level}%.",
        "GreyWater_title": "Vuilwatertank is bijna vol",
        "GreyWater": "{name}: vuil water staat op {level}%.",
    },
}


def tanks_on(bus: Any, topic: str) -> list[int]:
    """The address of every tank sensor of this kind the bus has heard from."""
    return bus.publishers(topic, "Level") if bus is not None else []


def _store(hass: HomeAssistant, entry_id: str) -> Any:
    from homeassistant.helpers.storage import Store

    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.tank_alert.{entry_id}")


async def async_remove(hass: HomeAssistant, entry_id: str) -> None:
    """Drop what was told with its panel."""
    await _store(hass, entry_id).async_remove()


class TankAlert:
    """Watches one panel's tanks and tells the phones chosen in the options."""

    def __init__(self, hass: HomeAssistant, entry: Any, coordinator: Any) -> None:
        self.hass = hass
        self._entry = entry
        self._coordinator = coordinator
        self._store = _store(hass, entry.entry_id)
        # Since when each tank has been at its alert level.
        self._since: dict[str, float] = {}
        # Tanks already told about. Kept on disk, or every restart of Home
        # Assistant with a low tank would send the message again.
        self._told: set[str] = set()
        self._unsub: Callable[[], None] | None = None

    async def async_start(self) -> None:
        """Load what was told and start watching."""
        from homeassistant.helpers.event import async_track_time_interval

        try:
            self._told = set((await self._store.async_load() or {}).get("told", ()))
        except Exception:  # noqa: BLE001 - at worst a message is sent twice
            LOGGER.debug("Truma: could not load the tank alerts", exc_info=True)
        self._unsub = async_track_time_interval(self.hass, self._async_tick, _TICK)

    def async_stop(self) -> None:
        """Stop watching."""
        if self._unsub is not None:
            self._unsub()
            self._unsub = None

    async def _async_tick(self, _now: datetime | None = None) -> None:
        # The options are read here, so a change to them needs no reload.
        options = self._entry.options
        phones = list(options.get(CONF_TANK_PHONES) or ())
        bus = self._coordinator.data
        if not phones or not bus.connected:
            # A reading from before a drop may be hours old, so after one the
            # level has to hold afresh.
            self._since.clear()
            return
        fresh = int(options.get(CONF_FRESH_BELOW, DEFAULT_FRESH_BELOW))
        grey = int(options.get(CONF_GREY_ABOVE, DEFAULT_GREY_ABOVE))
        told = set(self._told)
        for topic in (FRESH, GREY):
            for addr in tanks_on(bus, topic):
                level = bus.devices[addr].get(topic, "Level")
                if isinstance(level, bool) or not isinstance(level, (int, float)):
                    continue
                if topic == FRESH:
                    due = level <= fresh
                    clear = level >= min(100, fresh + _MARGIN)
                else:
                    due = level >= grey
                    clear = level <= max(0, grey - _MARGIN)
                self._note(f"{topic}_{addr:04X}", topic, level, due, clear, phones)
        if told != self._told:
            self._store.async_delay_save(
                lambda: {"told": sorted(self._told)}, _SAVE_DELAY
            )

    def _note(
        self, tank: str, topic: str, level: float, due: bool, clear: bool, phones: list[str]
    ) -> None:
        """One look at one tank: wait for it to hold, then tell or re-arm."""
        if not (clear if tank in self._told else due):
            self._since.pop(tank, None)
            return
        now = self.hass.loop.time()
        if now - self._since.setdefault(tank, now) < _HOLD:
            return
        del self._since[tank]
        if tank in self._told:
            self._told.discard(tank)
            return
        self._told.add(tank)
        texts = texts_for(self.hass, _TEXTS)
        async_alert(
            self.hass,
            phones,
            texts[f"{topic}_title"],
            texts[topic].format(name=self._entry.title, level=round(level)),
            f"truma_tank_{tank}_{self._entry.entry_id}",
        )

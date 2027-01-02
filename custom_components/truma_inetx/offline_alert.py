"""A message to chosen phones when the panel stays out of reach.

Short drops are normal and mend themselves, over a proxy in about 45 seconds,
so nothing is sent until the panel has been unreachable for as long as the
owner set. One message then, and one when it is back; no more in between.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant

from .const import LOGGER

CONF_ALERT_PHONES = "alert_phones"
CONF_ALERT_AFTER = "alert_after_minutes"
DEFAULT_ALERT_AFTER = 10

_TICK = timedelta(seconds=30)

_TEXTS = {
    "en": {
        "off_title": "Truma is offline",
        "off": "Home Assistant hasn't reached {name} for {minutes} minutes. "
        "It keeps trying by itself.",
        "on_title": "Truma is back",
        "on": "Home Assistant is connected to {name} again.",
    },
    "de": {
        "off_title": "Truma ist offline",
        "off": "Home Assistant erreicht {name} seit {minutes} Minuten nicht. "
        "Es wird weiter versucht.",
        "on_title": "Truma ist wieder da",
        "on": "Home Assistant ist wieder mit {name} verbunden.",
    },
    "fr": {
        "off_title": "Truma est hors ligne",
        "off": "Home Assistant n'a pas pu joindre {name} depuis {minutes} minutes. "
        "Les tentatives continuent automatiquement.",
        "on_title": "Truma est de nouveau en ligne",
        "on": "Home Assistant est de nouveau connecté à {name}.",
    },
    "nl": {
        "off_title": "Truma is offline",
        "off": "Home Assistant kan {name} al {minutes} minuten niet bereiken. "
        "Het blijft het vanzelf proberen.",
        "on_title": "Truma is weer online",
        "on": "Home Assistant is weer verbonden met {name}.",
    },
}


def async_phones(hass: HomeAssistant) -> dict[str, str]:
    """The notify action of each phone with the Home Assistant app, by name."""
    actions = hass.services.async_services().get("notify", {})
    return {
        action: action.removeprefix("mobile_app_").replace("_", " ")
        for action in sorted(actions)
        if action.startswith("mobile_app_")
    }


def texts_for(hass: HomeAssistant, texts: dict[str, dict[str, str]]) -> dict[str, str]:
    """The messages in Home Assistant's own language, or in English."""
    language = str(getattr(hass.config, "language", "en")).split("-")[0]
    return texts.get(language, texts["en"])


def async_alert(
    hass: HomeAssistant, phones: list[str], title: str, message: str, tag: str
) -> None:
    """Send one message to each phone. One that fails doesn't stop the others."""
    data = {
        "title": title,
        "message": message,
        "data": {
            # A later message with the same tag takes the place of this one.
            "tag": tag,
            # Android delivers at once rather than when the phone wakes.
            "ttl": 0,
            "priority": "high",
        },
    }
    for phone in phones:
        if not hass.services.has_service("notify", phone):
            LOGGER.warning(
                "Truma: can't alert %s, Home Assistant no longer has it", phone
            )
            continue
        hass.async_create_task(_async_send(hass, phone, data))


async def _async_send(hass: HomeAssistant, phone: str, data: dict[str, Any]) -> None:
    try:
        await hass.services.async_call("notify", phone, data, blocking=True)
    except Exception as exc:  # noqa: BLE001 - e.g. no internet in the van
        LOGGER.warning("Truma: the alert to %s was not sent: %s", phone, exc)


class OfflineAlert:
    """Watches one panel's link and tells the phones chosen in the options."""

    def __init__(self, hass: HomeAssistant, entry: Any, coordinator: Any) -> None:
        self.hass = hass
        self._entry = entry
        self._coordinator = coordinator
        self._down_since: float | None = None
        # The phones told it is offline, who are the ones to tell it is back.
        self._told: list[str] = []
        self._unsubs: list[Callable[[], None]] = []

    def async_start(self) -> None:
        """Watch the link: its changes as they come, the time by a tick."""
        from homeassistant.helpers.event import async_track_time_interval

        self._note_link()
        self._unsubs = [
            self._coordinator.async_add_listener(self._note_link),
            async_track_time_interval(self.hass, self._async_tick, _TICK),
        ]

    def async_stop(self) -> None:
        """Stop watching."""
        while self._unsubs:
            self._unsubs.pop()()

    def _note_link(self) -> None:
        if not self._coordinator.data.connected:
            if self._down_since is None:
                self._down_since = self.hass.loop.time()
            return
        self._down_since = None
        if self._told:
            phones, self._told = self._told, []
            self._send(phones, "on")

    async def _async_tick(self, _now: datetime | None = None) -> None:
        # The options are read here, so a change to them needs no reload.
        phones = list(self._entry.options.get(CONF_ALERT_PHONES) or ())
        minutes = int(self._entry.options.get(CONF_ALERT_AFTER, DEFAULT_ALERT_AFTER))
        if (
            not phones
            or self._told
            or self._down_since is None
            or self.hass.loop.time() - self._down_since < minutes * 60
        ):
            return
        self._told = phones
        self._send(phones, "off", minutes)

    def _send(self, phones: list[str], kind: str, minutes: int = 0) -> None:
        texts = texts_for(self.hass, _TEXTS)
        async_alert(
            self.hass,
            phones,
            texts[f"{kind}_title"],
            texts[kind].format(name=self._entry.title, minutes=minutes),
            # The same tag, so "back" takes the place of "offline".
            f"truma_offline_{self._entry.entry_id}",
        )

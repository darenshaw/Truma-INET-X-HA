"""What changed on the Truma side, and when, for the diagnostics download.

A panel update can change what the panel sends. Without a record, a report that
"it worked last week" gives no way to tell a new panel version from a new
version of this integration. This keeps the first look at each device and every
change since: software versions, the error catalogue, values that were not
there before, faults coming and going, and the panel's local time against UTC.
The connects and drops are in history.py, and Home Assistant's own side in
requirements.py.

It reads the bus and nothing else: it never writes to the panel or touches the
link, and a record that goes wrong costs the record, never the session. Serial
numbers, addresses and the names people give things are left out.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant

from .const import DOMAIN, LOGGER

STORAGE_VERSION = 1
# The first look is always kept, so this is that one and the latest 49.
EVENTS_KEPT = 50
_CHECK_EVERY = timedelta(minutes=1)
_SAVE_DELAY = 60  # seconds
_PANEL = 0x0101
# Phones and this integration's own app identity. They come and go, and their
# names are people's.
_APP_CLASS = 0x05

FIRST_SEEN = "first_seen"
DEVICE_ADDED = "device_added"
SOFTWARE_CHANGED = "software_changed"
CATALOGUE_CHANGED = "error_catalogue_changed"
VALUES_ADDED = "values_added"
CLOCK_OFFSET_CHANGED = "clock_offset_changed"
FAULT_RAISED = "fault_raised"
FAULT_CLEARED = "fault_cleared"


def _devices(bus: Any) -> dict[int, Any]:
    return {a: d for a, d in sorted(bus.devices.items()) if d.cls != _APP_CLASS}


def _faults(bus: Any) -> dict[str, list[int]]:
    """The fault codes each device is raising. Not a key for one that has not said."""
    found = {}
    for addr, device in _devices(bus).items():
        errors = device.get("ErrorReset", "ErrCode")
        if isinstance(errors, list):
            found[f"0x{addr:04X}"] = sorted(
                {e["code"] for e in errors if isinstance(e, dict) and "code" in e}
            )
    return found


def _clock_offset(panel: Any) -> int | None:
    """Minutes the panel's local time is ahead of UTC, to the quarter hour.

    ``LocalTime`` is new in panel software 3.6. The two arrive in frames of
    their own, so a minute's difference between them is not an offset.
    """
    system = panel.get("TimeAndDate", "SystemTime")
    local = panel.get("TimeAndDate", "LocalTime")
    if not isinstance(system, int) or not isinstance(local, int):
        return None
    return round((local - system) / 900) * 15


def snapshot(bus: Any) -> dict[str, Any]:
    """What is compared from one look to the next, JSON-safe."""
    devices = _devices(bus)
    panel = devices.get(_PANEL)
    return {
        "software": {f"0x{a:04X}": d.firmware for a, d in devices.items()},
        "models": {f"0x{a:04X}": d.get("Identify", "Name") for a, d in devices.items()},
        "error_catalogue": panel.get("Panel", "ErrCatVer") if panel else None,
        "clock_offset_min": _clock_offset(panel) if panel else None,
        "values": sorted(f"0x{a:04X} {key}" for a, d in devices.items() for key in d.params),
    }


def _previous_software(bus: Any) -> str | None:
    """The version the panel says it was updated from."""
    panel = bus.devices.get(_PANEL)
    if panel is None:
        return None
    parts = [
        panel.get("Install", f"SwPrevious{part}") for part in ("Maj", "Min", "BgFx")
    ]
    return None if None in parts else ".".join(str(part) for part in parts)


def _store(hass: HomeAssistant, entry_id: str) -> Any:
    from homeassistant.helpers.storage import Store

    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.panel_timeline.{entry_id}")


async def async_remove(hass: HomeAssistant, entry_id: str) -> None:
    """Drop the record with its panel."""
    await _store(hass, entry_id).async_remove()


class PanelTimeline:
    """Watches one panel's bus and keeps the record of what changed on it."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        coordinator: Any,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.hass = hass
        self._store = _store(hass, entry_id)
        self._coordinator = coordinator
        self._clock = clock
        self.events: list[dict[str, Any]] = []
        # The last look that was recorded, and the one waiting to be confirmed.
        self._known: dict[str, Any] | None = None
        self._pending: dict[str, Any] | None = None
        self._faults: dict[str, list[int]] = {}
        self._unsubs: list[Callable[[], None]] = []

    async def async_start(self) -> None:
        """Load the record and start watching. Never raises."""
        try:
            from homeassistant.helpers.event import async_track_time_interval

            data = await self._store.async_load() or {}
            self.events = [e for e in data.get("events", []) if isinstance(e, dict)]
            self._known = data.get("known") or None
            self._faults = data.get("faults") or {}
            self._unsubs = [
                self._coordinator.async_add_listener(self.note_faults),
                async_track_time_interval(self.hass, self._async_tick, _CHECK_EVERY),
            ]
        except Exception:  # noqa: BLE001 - a record must never cost a setup
            LOGGER.debug("Truma: could not start the panel timeline", exc_info=True)

    def async_stop(self) -> None:
        """Stop watching."""
        while self._unsubs:
            self._unsubs.pop()()

    async def _async_tick(self, _now: Any) -> None:
        self.check()

    def _live(self) -> Any:
        """The bus, once it is connected and every device has been asked."""
        bus = self._coordinator.data
        return bus if bus is not None and bus.connected and bus.discovered else None

    def _add(self, kind: str, **fields: Any) -> None:
        self.events.append({"at": self._clock().isoformat(), "event": kind, **fields})
        if len(self.events) > EVENTS_KEPT:
            del self.events[1]

    def _save(self) -> None:
        self._store.async_delay_save(
            lambda: {"events": self.events, "known": self._known, "faults": self._faults},
            _SAVE_DELAY,
        )

    def note_faults(self) -> None:
        """Record a fault the moment it comes or goes. Never raises."""
        try:
            if (bus := self._live()) is None:
                return
            changed = False
            for addr, codes in _faults(bus).items():
                before = self._faults.get(addr, [])
                for code in codes:
                    if code not in before:
                        self._add(FAULT_RAISED, device=addr, code=code)
                for code in before:
                    if code not in codes:
                        self._add(FAULT_CLEARED, device=addr, code=code)
                if codes != before:
                    self._faults[addr] = codes
                    changed = True
            if changed:
                self._save()
        except Exception:  # noqa: BLE001
            LOGGER.debug("Truma: could not record the faults", exc_info=True)

    def check(self) -> None:
        """Compare the bus with the last look. Never raises.

        A change counts once two looks a minute apart agree on it: a version is
        four numbers and each arrives by itself, so a look in between would
        record a version that never existed.
        """
        try:
            if (bus := self._live()) is None:
                self._pending = None
                return
            now = snapshot(bus)
            if now != self._pending:
                self._pending = now
                return
            if self._known is None:
                self._add(
                    FIRST_SEEN,
                    software=now["software"],
                    models=now["models"],
                    panel_updated_from=_previous_software(bus),
                    error_catalogue=now["error_catalogue"],
                    clock_offset_min=now["clock_offset_min"],
                    values=len(now["values"]),
                )
                self._known = now
            elif not self._compare(now, _previous_software(bus)):
                return
            self._save()
        except Exception:  # noqa: BLE001
            LOGGER.debug("Truma: the panel timeline check failed", exc_info=True)

    def _compare(self, now: dict[str, Any], updated_from: str | None) -> bool:
        """Record what differs, and whether anything did."""
        known, count = self._known, 0
        assert known is not None
        for addr, version in now["software"].items():
            if addr not in known["software"]:
                self._add(
                    DEVICE_ADDED, device=addr, model=now["models"][addr], software=version
                )
            elif version is not None and version != known["software"][addr]:
                self._add(
                    SOFTWARE_CHANGED,
                    device=addr,
                    model=now["models"][addr],
                    **{"from": known["software"][addr], "to": version},
                    **({"panel_updated_from": updated_from} if addr == f"0x{_PANEL:04X}" else {}),
                )
            else:
                continue
            count += 1
        for key, kind in (
            ("error_catalogue", CATALOGUE_CHANGED),
            ("clock_offset_min", CLOCK_OFFSET_CHANGED),
        ):
            if now[key] is not None and now[key] != known[key]:
                self._add(kind, **{"from": known[key], "to": now[key]})
                count += 1
        # Only what is new. A value the panel has stopped sending keeps its last
        # reading on the bus, so it can't be told from one that has not changed.
        if added := sorted(set(now["values"]) - set(known["values"])):
            self._add(VALUES_ADDED, values=added)
            count += 1
        if count:
            # What a look lacks is not forgotten, or it would be "new" again.
            self._known = now | {
                "software": known["software"]
                | {a: v for a, v in now["software"].items() if v is not None},
                "models": known["models"] | now["models"],
                "values": sorted(set(known["values"]) | set(now["values"])),
                **{
                    key: known[key] if now[key] is None else now[key]
                    for key in ("error_catalogue", "clock_offset_min")
                },
            }
        return bool(count)

    def as_dict(self) -> dict[str, Any]:
        """For the diagnostics download, oldest first."""
        return {"events": [dict(event) for event in self.events]}

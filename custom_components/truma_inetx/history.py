"""A short record of the panel's connection, kept whether or not debug is on.

Issue #28 is why this exists: a link dropped at 03:00, and the only lines in
the log were warnings written hours later. Why it dropped, which proxy carried
it and what else was holding that proxy's connections were all in debug lines
nobody had switched on. This keeps the last few connects, drops and failed
attempts in memory, so a diagnostics download taken afterwards has them, and
the diagnostic sensors can show the latest of them.

From 3.10 it is also kept on disk, because the restart people try first when a
link is lost used to take the explanation with it.

Nothing here touches the connection. Every entry point is safe to call with
anything: a recording that went wrong costs the record, never the session.
"""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from .const import DOMAIN, LOGGER

# Enough for a night of retries at the longest backoff, small enough that a
# diagnostics download stays readable.
HISTORY_LENGTH = 50

STORAGE_VERSION = 1
# Short, because a van's power can go without warning.
_SAVE_DELAY = 15  # seconds

# How many of the panel's own recent addresses to remember; it changes them.
_ADDRESSES_KEPT = 20

CONNECTED = "connected"
DISCONNECTED = "disconnected"
CONNECT_FAILED = "connect_failed"
REPAIR_ASKED = "repair_asked"
NO_ROUTE = "no_route"
# The proxy went offline, and it was the only way to the panel.
PROXY_OFFLINE = "proxy_offline"
# The session failed while the Bluetooth link stayed up, and was started again
# on that link (coordinator._restart_in_link). Not a drop.
SESSION_RESTARTED = "session_restarted"
# Home Assistant or the integration started, and the record carried on from
# what was saved. Without it a connect before and one after would read as one.
RECORD_RESUMED = "record_resumed"

# Reasons are free text from the session; a state longer than this is refused
# by Home Assistant, and a reason this long is a traceback, not a reason.
_MAX_TEXT = 200


def _now() -> datetime:
    return datetime.now(UTC)


def _short(text: Any) -> str | None:
    if text is None:
        return None
    text = str(text).strip()
    if len(text) > _MAX_TEXT:
        text = text[: _MAX_TEXT - 1] + "…"
    return text or None


def _when(text: Any) -> datetime | None:
    """A saved time, or None. Without a zone it would break the sensor."""
    if not text:
        return None
    at = datetime.fromisoformat(text)
    return at if at.tzinfo else at.replace(tzinfo=UTC)


def _plain(value: Any) -> Any:
    """A value fit for the record and for JSON, or None if it is neither."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, (list, dict)):
        try:
            json.dumps(value)
        except (TypeError, ValueError):
            return None
        return value
    try:
        return _short(value)
    except Exception:  # noqa: BLE001 - a value that cannot say what it is
        return None


class ConnectionHistory:
    """The last few connection events, and the figures drawn from them."""

    def __init__(self, length: int = HISTORY_LENGTH, clock=_now) -> None:
        self._events: deque[dict[str, Any]] = deque(maxlen=length)
        self._clock = clock
        self.last_disconnect_at: datetime | None = None
        self.last_disconnect_reason: str | None = None
        self.failed_in_a_row: int = 0
        self.connected_via: str | None = None
        self.rssi: int | None = None
        # When the record began, which a restart does not change.
        try:
            self.since: datetime | None = clock()
        except Exception:  # noqa: BLE001 - see record()
            self.since = None
        self._connected_at: datetime | None = None
        self._panel_addresses: deque[str] = deque(maxlen=_ADDRESSES_KEPT)

    def record(self, kind: str, **fields: Any) -> None:
        """Add one event. Never raises."""
        try:
            at = self._clock()
            event: dict[str, Any] = {"at": at.isoformat(), "event": kind}
            for key, value in fields.items():
                value = _plain(value)
                if value is not None:
                    event[key] = value
            if kind == DISCONNECTED and self._connected_at is not None:
                event["connected_for_s"] = round((at - self._connected_at).total_seconds())
            last = self._events[-1] if self._events else None
            if kind == CONNECTED and last is not None and last["event"] == CONNECTED:
                # Back-to-back connects with no drop between them are poll
                # mode taking a reading; one line with a count keeps them from
                # pushing the drops and failures out of the record.
                event["times"] = int(last.get("times", 1)) + 1
                self._events[-1] = event
            else:
                self._events.append(event)
            rssi = fields.get("rssi")
            if isinstance(rssi, int):
                self.rssi = rssi
            if kind == CONNECTED:
                self.failed_in_a_row = 0
                restarted = last is not None and last["event"] == SESSION_RESTARTED
                if not restarted or self._connected_at is None:
                    # After a restart it is still the same link, so
                    # ``connected_for_s`` counts from when that came up.
                    self._connected_at = at
                self.connected_via = event.get("via") or self.connected_via
            elif kind == DISCONNECTED:
                self.last_disconnect_at = at
                self._connected_at = None
                self.last_disconnect_reason = event.get("reason") or "unknown"
            elif kind == CONNECT_FAILED:
                self.failed_in_a_row += 1
        except Exception:  # noqa: BLE001 - a record must never cost a session
            return

    def remember_address(self, address: Any) -> None:
        """Note an address the panel was dialled on. Never raises.

        Kept only to recognise a link still held under it, so it is not in
        ``as_dict`` and never reaches a download.
        """
        try:
            address = str(address).upper()
            if address in self._panel_addresses:
                self._panel_addresses.remove(address)
            self._panel_addresses.append(address)
        except Exception:  # noqa: BLE001 - a record must never cost a session
            return

    def saved(self) -> dict[str, Any]:
        """What is kept over a restart."""
        return {
            "since": self.since.isoformat() if self.since else None,
            "last_disconnect_at": (
                self.last_disconnect_at.isoformat() if self.last_disconnect_at else None
            ),
            "last_disconnect_reason": self.last_disconnect_reason,
            "events": self.events,
        }

    def restore(self, data: Any) -> None:
        """Carry on from a saved record. Never raises.

        Only what happened comes back. The count of failed connects, the signal
        and the adapter describe the link now, and start afresh with it.
        """
        try:
            events = [
                dict(event)
                for event in data["events"]
                if isinstance(event, dict) and "at" in event and "event" in event
            ]
            since = _when(data.get("since"))
            dropped_at = _when(data.get("last_disconnect_at"))
            reason = _short(data.get("last_disconnect_reason"))
        except Exception:  # noqa: BLE001 - a damaged record is no record
            return
        if not events:
            return
        self._events.extend(events)
        self.since = since or self.since
        self.last_disconnect_at = dropped_at
        self.last_disconnect_reason = reason
        self._add_resumed()

    def _add_resumed(self) -> None:
        last = self._events[-1]
        times = 1
        if last["event"] == RECORD_RESUMED:
            # Restarts with nothing between them are one line.
            times += int(last.get("times", 1))
            self._events.pop()
        self.record(RECORD_RESUMED, times=times if times > 1 else None)

    @property
    def panel_addresses(self) -> tuple[str, ...]:
        return tuple(self._panel_addresses)

    @property
    def events(self) -> list[dict[str, Any]]:
        """Oldest first, as copies."""
        return [dict(event) for event in self._events]

    def as_dict(self) -> dict[str, Any]:
        """Everything, JSON-safe, for the diagnostics download."""
        return {
            "recording_since": self.since.isoformat() if self.since else None,
            "last_disconnect_at": (
                self.last_disconnect_at.isoformat() if self.last_disconnect_at else None
            ),
            "last_disconnect_reason": self.last_disconnect_reason,
            "failed_connects_in_a_row": self.failed_in_a_row,
            "connected_via": self.connected_via,
            "rssi": self.rssi,
            "events": self.events,
        }


def slots_for_record(
    uses: list, label: Callable[[str], str] | None = None
) -> list[dict[str, Any]] | None:
    """The slot snapshot as plain data for an event, or None if none reported.

    ``label`` says what each address belongs to. The addresses are redacted in
    a download, so without it the file says how many connections are held but
    not whether one of them is the panel's own.
    """
    try:
        out = [
            {
                "adapter": use.name,
                "in_use": use.in_use,
                "slots": use.slots,
                "held_by": list(use.allocated),
            }
            | ({"held_for": [label(a) for a in use.allocated]} if label else {})
            for use in uses
        ]
    except Exception:  # noqa: BLE001
        return None
    return out or None


def _store(hass: Any, entry_id: str) -> Any:
    from homeassistant.helpers.storage import Store

    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.connection_history.{entry_id}")


async def async_remove(hass: Any, entry_id: str) -> None:
    """Drop the record with its panel."""
    await _store(hass, entry_id).async_remove()


class HistoryKeeper:
    """Keeps one panel's record on disk. Nothing here raises."""

    def __init__(self, hass: Any, entry_id: str, history: ConnectionHistory) -> None:
        self._store = _store(hass, entry_id)
        self._history = history
        self._loaded = False

    async def async_load(self) -> None:
        """Take up the saved record, before the first connect is recorded."""
        try:
            if data := await self._store.async_load():
                self._history.restore(data)
        except Exception:  # noqa: BLE001 - a record must never cost a setup
            LOGGER.debug("Truma: could not load the connection record", exc_info=True)
        self._loaded = True

    def schedule_save(self) -> None:
        """Write the record shortly."""
        try:
            self._store.async_delay_save(self._history.saved, _SAVE_DELAY)
        except Exception:  # noqa: BLE001
            LOGGER.debug("Truma: could not save the connection record", exc_info=True)

    async def async_flush(self) -> None:
        """Write it now: a reload reads it back before a delayed save is due."""
        if not self._loaded:
            return  # it would write an empty record over the saved one
        try:
            await self._store.async_save(self._history.saved())
        except Exception:  # noqa: BLE001
            LOGGER.debug("Truma: could not save the connection record", exc_info=True)

"""Bluetooth connection slots, read when a pairing fails (issue #28).

An ESPHome Bluetooth proxy holds only a few connections at a time (three by
default), shared by every integration that uses it. When another integration
keeps links open -- a battery monitor is the usual one in a van -- or a link
from an earlier attempt is still up, the proxy has no slot left for the panel.
The pairing then fails at the connect, before it reaches the panel, and the
only thing the log said was a timeout or ``ESP_GATT_ERROR``, which reads like a
range problem.

Home Assistant already knows how many slots each adapter or proxy has and how
many are free (Settings shows it as "2/3 active connections"). This reads the
same numbers so a failed pairing can say so. Best effort: an adapter that has
not reported slots yet (``slots == 0``) is left out, and a Home Assistant whose
habluetooth has moved the API costs only the extra hint.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from homeassistant.core import HomeAssistant

from .const import LOGGER


@dataclass(frozen=True)
class SlotUse:
    """Connection slots on one adapter or proxy."""

    source: str
    name: str
    slots: int
    free: int
    allocated: tuple[str, ...]

    @property
    def in_use(self) -> int:
        return self.slots - self.free

    def describe(self) -> str:
        return f"{self.name}: {self.in_use} of {self.slots} in use"


def slot_uses(
    allocations: Iterable[Any], name_of: Callable[[str], str | None]
) -> list[SlotUse]:
    """Turn habluetooth's allocations into ``SlotUse``, skipping unreported ones."""
    uses: list[SlotUse] = []
    for alloc in allocations or ():
        slots = int(getattr(alloc, "slots", 0) or 0)
        if slots <= 0:
            continue
        source = str(getattr(alloc, "source", ""))
        uses.append(
            SlotUse(
                source=source,
                name=name_of(source) or source,
                slots=slots,
                free=max(0, int(getattr(alloc, "free", 0) or 0)),
                allocated=tuple(getattr(alloc, "allocated", ()) or ()),
            )
        )
    return uses


def all_full(uses: list[SlotUse]) -> bool:
    """True when slots were reported and none is free anywhere."""
    return bool(uses) and all(use.free == 0 for use in uses)


def async_slot_uses(hass: HomeAssistant) -> list[SlotUse]:
    """Current slot use per adapter or proxy; empty if it cannot be read."""
    try:
        from habluetooth import get_manager

        manager = get_manager()
        allocations = manager.async_current_allocations()
    except Exception:  # noqa: BLE001 - a hint, never a reason to fail
        LOGGER.debug("Truma: could not read Bluetooth connection slots", exc_info=True)
        return []

    def name_of(source: str) -> str | None:
        try:
            scanner = manager.async_scanner_by_source(source)
        except Exception:  # noqa: BLE001
            return None
        return getattr(scanner, "name", None) if scanner is not None else None

    return slot_uses(allocations or (), name_of)


def async_scanner_name(source: str | None) -> str | None:
    """The friendly name Home Assistant shows for an adapter or proxy."""
    if not source:
        return None
    try:
        from habluetooth import get_manager

        scanner = get_manager().async_scanner_by_source(source)
    except Exception:  # noqa: BLE001 - a label, never a reason to fail
        return source
    return getattr(scanner, "name", None) or source

#!/usr/bin/env python3
"""Offline checks: a failed pairing says when the proxy has no free slot (#28).

A tester's pairing through an ESPHome proxy kept failing with a connect
timeout and then ``ESP_GATT_ERROR``, with the panel at -63 dBm. The proxy
shared its three connection slots with a battery-monitor integration, and the
log gave no hint of that. What it pins:

1. ``slot_uses`` skips adapters that have not reported slots and names the
   rest by their scanner,
2. ``all_full`` is true only when slots were reported and none is free,
3. a failed pairing with every slot taken shows ``no_free_slots`` with the
   usage in the message, and logs which devices hold the slots,
4. a failed pairing with a free slot, or with nothing reported, still shows
   ``pairing_failed``,
5. the slots are read before the entry being re-paired is set up again,
6. a pairing that bonds never reads them.

Run: ``python3 tests/test_pairing_slots.py``
"""

from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_discovery_rotation import CF, NAME, OLD_RPA  # noqa: E402

SLOTS = sys.modules[CF.__name__.rsplit(".", 1)[0] + ".slots"]
LOADED = CF.ConfigEntryState.LOADED
NOT_LOADED = CF.ConfigEntryState.NOT_LOADED
PROXY = "A8:42:E3:B9:B0:5A"


def _alloc(source, slots, free, allocated=()):
    return types.SimpleNamespace(
        source=source, slots=slots, free=free, allocated=list(allocated)
    )


def _use(slots, free, allocated=("C0:FF:EE:00:00:01",)):
    return SLOTS.slot_uses(
        [_alloc(PROXY, slots, free, allocated)],
        lambda _s: "Truma Bluetooth Proxy",
    )


def test_slot_uses_skips_unreported_and_names_the_rest() -> None:
    uses = SLOTS.slot_uses(
        [_alloc("00:00:00:00:00:01", 0, 0), _alloc(PROXY, 3, 1, ["AA", "BB"])],
        lambda s: "Truma Bluetooth Proxy" if s == PROXY else None,
    )
    assert len(uses) == 1, uses
    assert uses[0].describe() == "Truma Bluetooth Proxy: 2 of 3 in use", uses[0]
    assert uses[0].allocated == ("AA", "BB")
    unnamed = SLOTS.slot_uses([_alloc(PROXY, 3, 0)], lambda _s: None)
    assert unnamed[0].name == PROXY


def test_all_full() -> None:
    assert SLOTS.all_full(_use(3, 0))
    assert not SLOTS.all_full(_use(3, 1))
    assert not SLOTS.all_full([])
    two = _use(3, 0) + SLOTS.slot_uses([_alloc("B", 3, 2)], lambda _s: None)
    assert not SLOTS.all_full(two), "a free slot elsewhere is still a route"


def _submit(uses, *, bonded=False, source="reauth"):
    did: list = []
    shown: dict = {}
    entry = types.SimpleNamespace(entry_id="e1", state=LOADED)

    class _Entries:
        async def async_unload(self, _entry_id):
            entry.state = NOT_LOADED
            return True

        async def async_setup(self, _entry_id):
            did.append("setup")
            entry.state = LOADED
            return True

    async def _bond(*_a, **_kw):
        return bonded, None

    def _read(_hass):
        did.append(("read", entry.state))
        return uses

    CF.ensure_bonded = _bond
    CF.async_slot_uses = _read
    flow = CF.TrumaConfigFlow()
    flow.hass = types.SimpleNamespace(data={}, config_entries=_Entries())
    flow.source = source
    flow._name, flow._address = NAME, OLD_RPA
    flow._connectable_adapter_path = lambda: None
    flow._get_reconfigure_entry = flow._get_reauth_entry = lambda: entry
    flow.async_update_reload_and_abort = lambda *_a, **_kw: did.append("reload")
    flow.async_create_entry = lambda **_kw: did.append("create")

    def _show(**kw):
        shown.update(kw)
        did.append("form")

    flow.async_show_form = _show
    asyncio.run(flow.async_step_pair({}))
    return did, shown


def test_full_proxy_is_named_in_the_error() -> None:
    did, shown = _submit(_use(3, 0))
    assert shown["errors"] == {"base": "no_free_slots"}, shown
    assert shown["description_placeholders"]["slots"] == (
        "Truma Bluetooth Proxy: 3 of 3 in use"
    ), shown
    assert did[0] == ("read", NOT_LOADED), "slots must be read before the setup"
    assert did[1] == "setup", did


def test_free_slot_or_nothing_reported_keeps_the_general_error() -> None:
    for uses in (_use(3, 1), []):
        _did, shown = _submit(uses)
        assert shown["errors"] == {"base": "pairing_failed"}, shown
        assert shown["description_placeholders"]["name"] == NAME


def test_a_bond_never_reads_slots() -> None:
    did, _ = _submit(_use(3, 0), bonded=True)
    assert not any(isinstance(d, tuple) and d[0] == "read" for d in did), did


def test_reading_slots_without_habluetooth_is_harmless() -> None:
    # No habluetooth in this interpreter: the hint is skipped, nothing raises.
    assert SLOTS.async_slot_uses(object()) == []


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")

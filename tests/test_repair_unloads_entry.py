#!/usr/bin/env python3
"""Offline checks for who may dial the panel while it is being re-paired.

The running session and the pairing step both dial the panel, and take turns
failing if both run (upstream #33). What it pins:

1. Reconfigure and the re-pair prompt unload a loaded entry before pairing,
2. a failed or crashed pairing sets it up again,
3. a successful one leaves that to the reload that ends the flow,
4. first-time setup has no entry and touches none,
5. clearing the proxies' old pairing is offered only after a failure, and is
   passed on only when ticked.

Run: ``python3 tests/test_repair_unloads_entry.py``
"""

from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_discovery_rotation import CF, NAME, OLD_RPA, _Shown  # noqa: E402

LOADED = CF.ConfigEntryState.LOADED
NOT_LOADED = CF.ConfigEntryState.NOT_LOADED


def _submit(source: str, *, bonded=False, client=None, crash=False, answer=None):
    """Submit the pairing step once; return what happened, in order."""
    did: list = []
    entry = types.SimpleNamespace(entry_id="e1", state=LOADED)

    class _Entries:
        async def async_unload(self, entry_id):
            # Or the reload would keep the link that pairing needs closed.
            assert entry_id in flow.hass.data[CF.DOMAIN][CF.CLOSE_ON_UNLOAD]
            did.append("unload")
            entry.state = NOT_LOADED
            return True

        async def async_setup(self, entry_id):
            did.append("setup")
            entry.state = LOADED
            return True

    async def _bond(*_a, may_forget_bond=False, **_kw):
        did.append(("pair", entry.state, may_forget_bond))
        if crash:
            raise RuntimeError("boom")
        return bonded, client

    CF.ensure_bonded = _bond
    flow = CF.TrumaConfigFlow()
    flow.hass = types.SimpleNamespace(data={}, config_entries=_Entries())
    flow.source = source
    flow._name, flow._address = NAME, OLD_RPA
    flow._connectable_adapter_path = lambda: None
    flow._get_reconfigure_entry = flow._get_reauth_entry = lambda: entry
    flow.async_update_reload_and_abort = lambda *_a, **_kw: did.append("reload")
    flow.async_create_entry = lambda **_kw: did.append("create")
    try:
        asyncio.run(flow.async_step_pair(answer or {}))
    except _Shown:
        did.append("form")
    return did, flow


def test_a_repair_that_fails_puts_the_entry_back() -> None:
    for source in ("reconfigure", "reauth"):
        for crash in (False, True):
            did, _ = _submit(source, crash=crash)
            assert did == ["unload", ("pair", NOT_LOADED, False), "setup", "form"], did


def test_a_repair_that_bonds_is_loaded_once_by_the_reload() -> None:
    for source in ("reconfigure", "reauth"):
        for client in (None, object()):
            did, flow = _submit(source, bonded=True, client=client)
            assert did == ["unload", ("pair", NOT_LOADED, False), "reload"], did
            held = flow.hass.data.get("truma_inetx", {}).get("pending_clients", {})
            assert list(held.values()) == ([client] if client else []), held


def test_first_setup_touches_no_entry() -> None:
    did, _ = _submit("bluetooth", bonded=True)
    assert did == [("pair", LOADED, False), "create"], did


def test_the_consent_reaches_the_pairing_only_when_ticked() -> None:
    did, _ = _submit("reconfigure", answer={CF.CONF_FORGET_BOND: True})
    assert ("pair", NOT_LOADED, True) in did, did


def test_the_consent_is_offered_only_after_a_failure() -> None:
    offered: list[bool] = []
    CF.vol.Schema = lambda *_a, **_kw: offered.append(True)
    _did, flow = _submit("reconfigure")
    assert offered == [True], "not offered after a failure"
    offered.clear()
    fresh = CF.TrumaConfigFlow()
    fresh._name, fresh._address = NAME, OLD_RPA
    try:
        asyncio.run(fresh.async_step_pair())
    except _Shown:
        pass
    assert offered == [], "offered before anything has failed"


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"ok  {name}")

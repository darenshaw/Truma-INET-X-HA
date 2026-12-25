#!/usr/bin/env python3
"""Offline checks for what a download says about the proxies (issue #28).

What it pins:

1. each ESPHome proxy's version and health is in the file, and its IP address
   and Wi-Fi name are not,
2. an ESPHome device that is no proxy is left out, and one that cannot be read
   costs only its own lines,
3. a connection held for the panel is told from another integration's, also
   under an address the panel has since moved on from, with no address and no
   device name in the file,
4. a disconnect says how long the link lasted,
5. a device's firmware is written the way Truma writes it.

Run: ``python3 tests/test_diagnostics_proxies.py``
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import types
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_no_route_issue import PANEL, SCANNERS, _Info, _set_adverts  # noqa: E402
import stubs  # noqa: E402

BUS = sys.modules["truma_pkg.bus"]
HISTORY = sys.modules["truma_pkg.history"]
PROXIES = sys.modules["truma_pkg.proxies"]
stubs.mod("homeassistant.const", CONF_ADDRESS="address", CONF_NAME="name")
stubs.mod("homeassistant.helpers.entity_registry", async_get=lambda _hass: None)
stubs.mod("homeassistant.components.diagnostics", async_redact_data=stubs._redact)
if "homeassistant.loader" not in sys.modules:
    stubs.mod("homeassistant.loader", async_get_integration=None)
DIAG = stubs.load("diagnostics")

NS = types.SimpleNamespace
SOURCE = "A8:42:E3:B9:B0:5A"
OLD, NEW, BMS, STRANGER = (f"C0:FF:EE:00:00:0{n}" for n in range(1, 5))
LEAK = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b|iNetX-[0-9A-Fa-f]{6}")


def _info(**kw):
    return NS(**{"name": "van-proxy", "friendly_name": "Van proxy", "model": "esp32dev",
                 "esphome_version": "2026.12.2", "compilation_time": "2026-12-21 14:06",
                 "bluetooth_mac_address": SOURCE} | kw)


def _hass():
    sensors = {
        "sensor.a": ("Uptime", "3600", "s"),
        "sensor.b": ("WiFi Signal", "-58", "dBm"),
        "sensor.c": ("IP Address", "192.168.1.77", None),
        "sensor.d": ("Connected SSID", "DarensVan", None),
    }
    er = sys.modules["homeassistant.helpers.entity_registry"]
    er.async_entries_for_config_entry = lambda _r, entry_id: [
        NS(entity_id=e, original_name=v[0]) for e, v in sensors.items()
    ] if entry_id == "p" else []
    sys.modules["homeassistant.helpers"].entity_registry = er

    entries = [
        NS(entry_id="p", domain="esphome", unique_id=SOURCE, data={},
           runtime_data=NS(available=True, device_info=_info())),
        # A plug, and one that has not loaded.
        NS(entry_id="q", domain="esphome", unique_id="x", data={},
           runtime_data=NS(available=True, device_info=_info(bluetooth_mac_address=""))),
        NS(entry_id="r", domain="esphome", unique_id="y", data={}),
        NS(entry_id="b", domain="bms_ble", unique_id=BMS.lower(), data={}),
    ]
    return NS(
        config_entries=NS(async_entries=lambda domain=None: [
            e for e in entries if domain in (None, e.domain)]),
        states=NS(get=lambda e: NS(
            state=sensors[e][1], attributes={"unit_of_measurement": sensors[e][2]})),
    )


def test_proxy_version_and_health() -> None:
    details = PROXIES.async_proxy_details(_hass())
    assert details == [{
        "name": "Van proxy", "esphome_version": "2026.12.2",
        "compiled": "2026-12-21 14:06", "board": "esp32dev", "online": True,
        "uptime": "3600 s", "wifi_signal": "-58 dBm",
    }], details
    assert PROXIES.async_proxy_version(_hass(), SOURCE.lower()) == "2026.12.2"
    assert PROXIES.async_proxy_version(_hass(), "hci0") is None
    assert PROXIES.async_proxies_online(_hass()) == {"van-proxy": True}
    # Nothing readable is None, not "no proxies" and not an exception.
    assert PROXIES.async_proxy_details(None) is None


def test_the_download_says_who_holds_what() -> None:
    _set_adverts(_Info(name=PANEL, address=NEW))
    SCANNERS.clear()
    SCANNERS[NEW] = [
        NS(scanner=NS(source=s), advertisement=NS(rssi=r))
        for s, r in (("hci0", -78), (SOURCE, -63))
    ]
    h = HISTORY.ConnectionHistory()
    h.remember_address(OLD)
    uses = [NS(name=f"van-proxy ({SOURCE})", in_use=4, slots=4,
               allocated=(OLD, NEW, BMS, STRANGER))]
    DIAG.async_slot_uses = lambda _hass: uses
    entry = NS(as_dict=lambda: {"title": "x"}, runtime_data=NS(
        data=BUS.Bus(), unique_id=PANEL, last_update_success=False, history=h,
        address_kind="rpa", session_transport="proxy", writes_unconfirmed=0))
    download = asyncio.run(DIAG.async_get_config_entry_diagnostics(_hass(), entry))

    assert download["bluetooth_slots"][0]["held_for"] == [
        "this panel", "this panel", "bms_ble", "unknown device"
    ], download["bluetooth_slots"]
    assert download["esphome_proxies"][0]["esphome_version"] == "2026.12.2"
    assert [x["rssi"] for x in download["panel_heard_by"]] == [-63, -78]
    blob = json.dumps(download)
    assert not LEAK.findall(blob), LEAK.findall(blob)
    assert "192.168" not in blob and "DarensVan" not in blob


def test_a_disconnect_says_how_long_the_link_lasted() -> None:
    now = [datetime(2026, 12, 24, 16, 0, tzinfo=UTC)]
    h = HISTORY.ConnectionHistory(clock=lambda: now[0])
    h.record(HISTORY.CONNECTED)
    now[0] += timedelta(hours=7)
    h.record(HISTORY.DISCONNECTED, reason="x")
    assert h.events[-1]["connected_for_s"] == 7 * 3600
    h.record(HISTORY.DISCONNECTED, reason="x")
    assert "connected_for_s" not in h.events[-1], "no link, no length"
    assert h.as_dict()["recording_since"].startswith("2026-12-24T16:00")


def test_firmware() -> None:
    bus = BUS.Bus()
    for param, value in (("SwMaj", 3), ("SwMin", 6), ("SwBgFx", 18), ("SwBdNr", 1)):
        bus.update("Identify", param, value, 0x0101)
    bus.update("Identify", "Name", "Combi", 0x0201)
    assert bus.device(0x0101).firmware == "3.6.18.1"
    assert bus.device(0x0201).firmware is None


if __name__ == "__main__":
    stubs.run_tests(globals(), "diagnostics proxies")

"""What Home Assistant knows about the Bluetooth proxies, for a diagnostics file.

Two questions kept having to be asked by hand in issue #28: which ESPHome
version each proxy runs, and what is holding its connections. The second one
matters most after a drop: a proxy still holding a connection to the panel
while the integration says it is disconnected is a link stuck on the ESP32,
and with every address redacted the file could not show that.

Read-only and best effort, like ``slots.py``: anything that cannot be read
costs the line in the file, never the download or the session.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.core import HomeAssistant

from .const import LOGGER

# Readings a proxy's own sensors may offer that bear on a dropped link, by the
# words ESPHome users name them with. A list of what to take rather than what
# to leave out: a proxy also publishes its IP address and Wi-Fi name.
_HEALTH = {
    "uptime": ("uptime",),
    "wifi_signal": ("wifi signal", "wi-fi signal", "wifi rssi", "wi-fi rssi"),
    "reset_reason": ("reset reason",),
    "free_heap": ("heap free", "free heap"),
}

HELD_BY_PANEL = "this panel"
HELD_BY_UNKNOWN = "unknown device"


def _esphome_proxies(hass: HomeAssistant) -> list[tuple[Any, Any, Any]]:
    """``(entry, runtime data, device info)`` of every ESPHome device that is a proxy."""
    found = []
    for entry in hass.config_entries.async_entries("esphome"):
        data = getattr(entry, "runtime_data", None)
        info = getattr(data, "device_info", None)
        # Only a device built with the Bluetooth proxy gives this address.
        if info is not None and getattr(info, "bluetooth_mac_address", ""):
            found.append((entry, data, info))
    return found


def _proxy_health(hass: HomeAssistant, entry: Any) -> dict[str, str]:
    """Uptime, Wi-Fi signal and the like, where the proxy has such sensors.

    An uptime shorter than the time since the last drop says the proxy itself
    restarted, which nothing else in the file can.
    """
    try:
        from homeassistant.helpers import entity_registry as er

        health: dict[str, str] = {}
        for reg in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        ):
            name = str(reg.original_name or "").lower().replace("_", " ")
            state = hass.states.get(reg.entity_id)
            if state is None:
                continue
            for key, words in _HEALTH.items():
                if key not in health and any(word in name for word in words):
                    unit = state.attributes.get("unit_of_measurement")
                    health[key] = f"{state.state} {unit}" if unit else state.state
        return health
    except Exception:  # noqa: BLE001
        LOGGER.debug("Truma: could not read the proxy's sensors", exc_info=True)
        return {}


def async_proxies_online(hass: HomeAssistant) -> dict[str, bool] | None:
    """Whether Home Assistant could reach each proxy just now, by name."""
    try:
        return {
            info.name: bool(data.available)
            for _entry, data, info in _esphome_proxies(hass)
        } or None
    except Exception:  # noqa: BLE001
        return None


def async_offline_only(hass: HomeAssistant) -> list[str]:
    """The proxies' names, if every way to a panel is a proxy that is offline.

    Empty when any proxy is online, when a local adapter could carry the link,
    and when either can't be read: what is not known is not a fault. What Home
    Assistant last heard through a proxy stays on record for minutes after the
    proxy is gone, so "the panel is in range" means nothing by itself.
    """
    try:
        online = async_proxies_online(hass)
        if not online or any(online.values()):
            return []
        from habluetooth import get_manager

        from .bt import is_remote_scanner

        if any(not is_remote_scanner(s) for s in get_manager().async_current_scanners()):
            return []
        return sorted(online)
    except Exception:  # noqa: BLE001
        LOGGER.debug("Truma: could not tell whether a proxy is offline", exc_info=True)
        return []


def async_panel_heard_by(hass: HomeAssistant, name: str) -> list[dict[str, Any]] | None:
    """Every adapter or proxy that hears the panel now, strongest first."""
    try:
        from .bt import async_panel_heard
        from .slots import async_scanner_name

        return [
            {"adapter": async_scanner_name(source), "rssi": rssi}
            for source, rssi in sorted(
                async_panel_heard(hass, name).items(), key=lambda item: -item[1]
            )
        ]
    except Exception:  # noqa: BLE001
        LOGGER.debug("Truma: could not read who hears the panel", exc_info=True)
        return None


def async_proxy_details(hass: HomeAssistant) -> list[dict[str, Any]] | None:
    """Every ESPHome Bluetooth proxy and the version it runs.

    ``None`` when it could not be read, which is not the same as an empty list:
    that says Home Assistant has no ESPHome proxy.
    """
    try:
        return [
            {
                "name": getattr(info, "friendly_name", "") or getattr(info, "name", ""),
                "esphome_version": getattr(info, "esphome_version", "") or None,
                "compiled": getattr(info, "compilation_time", "") or None,
                "board": getattr(info, "model", "") or None,
                # Whether Home Assistant is talking to the proxy at all, which
                # is a different fault from the proxy not reaching the panel.
                "online": getattr(data, "available", None),
            }
            | _proxy_health(hass, entry)
            for entry, data, info in _esphome_proxies(hass)
        ]
    except Exception:  # noqa: BLE001 - a line in a file, never a reason to fail
        LOGGER.debug("Truma: could not read the ESPHome proxies", exc_info=True)
        return None


def async_proxy_version(hass: HomeAssistant, source: str | None) -> str | None:
    """The ESPHome version of the proxy with this scanner source, if it is one."""
    if not source:
        return None
    try:
        for _entry, _data, info in _esphome_proxies(hass):
            if info.bluetooth_mac_address.upper() == source.upper():
                return getattr(info, "esphome_version", "") or None
    except Exception:  # noqa: BLE001
        LOGGER.debug("Truma: could not read the proxy's version", exc_info=True)
    return None


def async_proxy_versions(hass: HomeAssistant) -> list[dict[str, Any]] | None:
    """Each proxy's ESPHome entry, name and version, for requirements.py.

    ``None`` when it could not be read, as in ``async_proxy_details``.
    """
    try:
        return [
            {
                "entry_id": entry.entry_id,
                "name": getattr(info, "friendly_name", "") or getattr(info, "name", ""),
                "version": getattr(info, "esphome_version", "") or None,
            }
            for entry, _data, info in _esphome_proxies(hass)
        ]
    except Exception:  # noqa: BLE001
        LOGGER.debug("Truma: could not read the ESPHome proxies", exc_info=True)
        return None


def async_proxy_update_entity(
    hass: HomeAssistant, entry_id: str, minimum: str
) -> str | None:
    """The update entity that would bring this proxy to ``minimum``, if any.

    ESPHome's own is off by default, and one that offers less than the minimum
    would only waste a build.
    """
    from homeassistant.helpers import entity_registry as er

    from .requirements import is_older, version_tuple

    for reg in er.async_entries_for_config_entry(er.async_get(hass), entry_id):
        if not reg.entity_id.startswith("update."):
            continue
        state = hass.states.get(reg.entity_id)
        if state is None or state.state != "on":
            continue
        latest = state.attributes.get("latest_version")
        if (
            int(state.attributes.get("supported_features") or 0) & 1  # INSTALL
            and not state.attributes.get("in_progress")
            and version_tuple(latest) is not None
            and not is_older(latest, minimum)
        ):
            return reg.entity_id
    return None


def async_proxy_users(hass: HomeAssistant, entry_id: str) -> list[str]:
    """The integrations holding a connection through this proxy right now."""
    try:
        from .const import DOMAIN
        from .slots import async_slot_uses

        source = next(
            info.bluetooth_mac_address.upper()
            for entry, _data, info in _esphome_proxies(hass)
            if entry.entry_id == entry_id
        )
        names = {e.unique_id or "" for e in hass.config_entries.async_entries(DOMAIN)}
        labels = [async_holder_label(hass, name) for name in names]
        users = set()
        for use in async_slot_uses(hass):
            if use.source.upper() != source:
                continue
            for address in use.allocated:
                found = {label(address) for label in labels}
                users.add(DOMAIN if HELD_BY_PANEL in found else found.pop())
        return sorted(users)
    except Exception:  # noqa: BLE001
        LOGGER.debug("Truma: could not read who uses the proxy", exc_info=True)
        return []


def async_holder_label(
    hass: HomeAssistant, name: str, panel_addresses: Iterable[str] = ()
) -> Callable[[str], str]:
    """A function saying what an address on a connection slot belongs to.

    "this panel", else the integration that owns the address (its domain, such
    as ``bms_ble``), else "unknown device". Never the address and never a name
    somebody gave a device: the file is posted in public.

    ``panel_addresses`` are those this session has dialled. The panel changes
    its address, so a link stuck under an earlier one is no longer on air and
    could not be recognised any other way.
    """
    owners: dict[str, str] = {}
    try:
        for entry in hass.config_entries.async_entries():
            for value in (entry.unique_id, entry.data.get("address")):
                if isinstance(value, str):
                    owners.setdefault(value.upper(), entry.domain)
    except Exception:  # noqa: BLE001
        LOGGER.debug("Truma: could not read who owns which address", exc_info=True)

    panel = {str(address).upper() for address in panel_addresses}
    try:
        from .bt import async_panel_addresses

        panel |= async_panel_addresses(hass, name)
    except Exception:  # noqa: BLE001
        LOGGER.debug("Truma: could not read the panel's addresses", exc_info=True)

    def label(address: str) -> str:
        address = str(address).upper()
        if address in panel:
            return HELD_BY_PANEL
        # Another panel's entry, on a Home Assistant with two, stays its domain.
        return owners.get(address, HELD_BY_UNKNOWN)

    return label

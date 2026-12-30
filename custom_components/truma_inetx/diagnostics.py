"""Diagnostics for Truma iNet X (BLE)."""

from __future__ import annotations

import re
from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import TrumaConfigEntry
from .history import slots_for_record
from .proxies import async_holder_label, async_panel_heard_by, async_proxy_details
from .slots import async_slot_uses

# The BLE address is a resolvable private address that still pins the panel to
# a location, and muid/uuid are the persisted app identity the panel bonds
# against. The bus carries addresses too, but not under names like these --
# see ``_ADDRESS_SHAPED`` below, which is what covers them.
# discovery_keys is here because redaction works on key names and that
# subtree hides the address inside a value: Home Assistant serialises the key
# as ``"repr": "DiscoveryKey(domain='bluetooth', key='76:32:EF:78:FD:1A',
# version=1)"``, which no address-named key matches. Every download written
# before this line carried the panel's address in it, the three attached to
# issue #22 included. The value pass below would now catch it as well; the key
# stays because the whole subtree is of no use to a reader anyway.
TO_REDACT = {
    CONF_ADDRESS,
    CONF_NAME,
    "title",
    "unique_id",
    "address",
    "muid",
    "uuid",
    "discovery_keys",
}

# Home Assistant's own marker, so a download carries one spelling however the
# value was reached.
REDACTED = "**REDACTED**"

# An address in every spelling a download has been seen carrying, and the
# panel's advertised name, whose last three bytes are its identity address.
#
# Key names cannot find these, which is why ``TO_REDACT`` is not the whole
# answer. On the bus a key name is the panel's own vocabulary rather than ours,
# and the addresses that are on it sit in *values* of keys that say nothing:
# the LevelControl gas-bottle sensors publish their own MAC as an ordinary
# string parameter, described as ``{"type": 4, "avail": 1}`` like any other,
# and measured on the vehicle of #35 as
#
#     "0x0603": {"params": {"BluetoothDevice.BleAddress": "90:7B:C6:..",
#                           "BluetoothDevice.BleAddressType": 0, ...
#
# with ``BleAddressType: 0`` saying they are public, so permanent rather than
# rotating. One of the two shared a prefix with that panel's identity address.
# Redacting only ``BleAddress`` by name would cover those two and nothing a
# device publishes next under another name.
#
# Values only, never keys: two addresses used as keys in one dict would redact
# to one key and silently drop an entry. ``tools/import_dump.py`` hunts the
# same patterns on the way into ``dumps/`` and refuses a file where one
# survives, which is what catches a download taken before this line existed.
_ADDRESS_SHAPED = (
    re.compile(r"\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b"),
    re.compile(r"\b(?:[0-9A-Fa-f]{2}-){5}[0-9A-Fa-f]{2}\b"),
    re.compile(r"iNetX-[0-9A-Fa-f]{6}"),
)


def redact_addresses(value: Any) -> Any:
    """Replace anything address-shaped in any string, at any depth."""
    if isinstance(value, dict):
        return {key: redact_addresses(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_addresses(item) for item in value]
    if isinstance(value, str):
        for pattern in _ADDRESS_SHAPED:
            value = pattern.sub(REDACTED, value)
    return value


# What names one particular unit rather than its kind: a serial number in
# whichever spelling a device uses, the unit's unique id and the thumbprint of
# its certificate. Matched on the parameter, so ``Identify.SerialNr`` on the
# bus and the plain ``serial`` beside a device are both covered.
_UNIT_ID = re.compile(r"(?:^|\.)(?:Serial\w*|UniqueID|CertThumb\w*)$", re.IGNORECASE)
_SERIAL = re.compile(r"(?:^|\.)Serial\w*$", re.IGNORECASE)

# The LevelControl gas-bottle sensors answer with a label where others have a
# serial: "LC-Rechts" is which bottle it is, not which unit. A serial that
# tells one unit from every other needs digits; a label has none, or the one of
# "LC-2".
_LABEL_DIGITS_MAX = 2

# A masked value is also hunted everywhere else in the file, unless it is so
# short that it would take unrelated text with it.
_HUNTED_LENGTH_MIN = 6


def _names_a_unit(key: str, value: Any) -> bool:
    """Whether this value, found under a unit-id key, has to go."""
    if value is None or isinstance(value, bool) or value in ("", 0, REDACTED):
        return False
    if not _SERIAL.search(key):
        return True
    return sum(char.isdigit() for char in str(value)) > _LABEL_DIGITS_MAX


def redact_unit_ids(value: Any) -> Any:
    """Mask serial numbers and whatever else identifies one unit.

    By parameter name first, because a serial has no shape of its own to hunt
    for. What was masked is then removed from every other string too, so a
    value the panel repeats under another name does not survive there.
    """
    found: set[str] = set()

    def mask(key: str, item: Any) -> Any:
        if isinstance(item, dict):
            return {k: mask(key, v) for k, v in item.items()}
        if isinstance(item, (list, tuple)):
            return [mask(key, v) for v in item]
        if not _names_a_unit(key, item):
            return item
        found.add(str(item))
        return REDACTED

    def by_name(item: Any) -> Any:
        if isinstance(item, dict):
            return {
                k: mask(k, v)
                if isinstance(k, str) and _UNIT_ID.search(k)
                else by_name(v)
                for k, v in item.items()
            }
        if isinstance(item, (list, tuple)):
            return [by_name(v) for v in item]
        return item

    def hunt(item: Any) -> Any:
        if isinstance(item, dict):
            return {k: hunt(v) for k, v in item.items()}
        if isinstance(item, list):
            return [hunt(v) for v in item]
        if isinstance(item, str):
            for unit in units:
                item = item.replace(unit, REDACTED)
        return item

    value = by_name(value)
    # Longest first, so one that contains another goes whole.
    units = sorted(
        (unit for unit in found if len(unit) >= _HUNTED_LENGTH_MIN),
        key=len,
        reverse=True,
    )
    return hunt(value)


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: TrumaConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry.

    The download is the evidence somebody pastes into an issue, so it is
    rendered the way the bus is read and quoted: every address in hex, and
    every value under the device that published it. json.dumps renders an int
    key as bare decimal -- 1539, not 0x0603 -- which then has to be converted
    by hand before it lines up with anything else in the report.

    Three passes of redaction, because they find different things. Key names
    cover the config entry, where the keys are Home Assistant's own and known.
    The address hunt covers everything, including the bus, where the keys are
    the panel's vocabulary and an address arrives as the value of one that says
    nothing about itself (#35). Serial numbers and unit ids go by the name of
    the parameter that carries them, wherever in the file that is.
    """
    coordinator = entry.runtime_data
    bus = coordinator.data
    bus_dict: dict[str, Any] | None = None
    if bus is not None:
        bus_dict = {
            "connected": bus.connected,
            # Whether startup has finished asking every device to describe
            # itself. A download taken before it has is a bus mid-discovery:
            # devices may still be nameless and parameters undescribed, which
            # is worth knowing before concluding anything from what is absent.
            "discovered": bus.discovered,
            "last_update": bus.last_update,
            "assigned_addr": f"0x{bus.assigned_addr:04X}",
            "devices": {
                f"0x{addr:04X}": asdict(bus.devices[addr]) | {
                    "addr": f"0x{addr:04X}",
                    # Not fields -- derived from the address and from
                    # Identify -- and exactly what a reader needs to tell two
                    # of a class apart without doing the arithmetic.
                    "cls": f"0x{bus.devices[addr].cls:02X}",
                    "instance": bus.devices[addr].instance,
                    "name": bus.devices[addr].name,
                    "serial": bus.devices[addr].serial,
                    "firmware": bus.devices[addr].firmware,
                }
                for addr in sorted(bus.devices)
            },
            # The question a reader would otherwise have to work out by hand:
            # which topics have more than one device behind them on *this*
            # vehicle. Usually empty, which is itself worth saying out loud --
            # it is what made a single flat view look right for so long.
            "contested_topics": {
                topic: [f"0x{addr:04X}" for addr in addrs]
                for topic, addrs in bus.contested_topics().items()
            },
            # Values that named no source device. Nothing reads these; they
            # are here so a bus that somehow published everything this way
            # does not simply look empty.
            "unattributed": bus.unattributed,
        }
    try:
        from homeassistant.loader import async_get_integration

        version = str((await async_get_integration(hass, DOMAIN)).version)
    except Exception:  # noqa: BLE001 - a download without it is still a download
        version = None
    history = getattr(coordinator, "history", None)
    requirements = getattr(coordinator, "requirements", None)
    timeline = getattr(coordinator, "timeline", None)
    # Unit ids first: a serial that happened to hold something address-shaped
    # would otherwise reach the second pass half masked.
    return redact_addresses(redact_unit_ids({
        # Read off the running code, so a report cannot carry a mistyped one.
        "integration_version": version,
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        # The last few connects, drops and failed attempts, recorded whether
        # or not debug logging was on, and each adapter's or proxy's
        # connections in use right now (issue #28). Addresses in them, the
        # devices holding a proxy's connections included, are redacted below
        # like every other; the counts stay.
        "connection_history": history.as_dict() if history is not None else None,
        # ``held_for`` beside each says what is holding it, so a link to the
        # panel still up while ``bus.connected`` is false can be seen.
        "bluetooth_slots": slots_for_record(
            async_slot_uses(hass),
            async_holder_label(
                hass,
                getattr(coordinator, "unique_id", "") or "",
                history.panel_addresses if history is not None else (),
            ),
        ),
        "esphome_proxies": async_proxy_details(hass),
        "panel_heard_by": async_panel_heard_by(
            hass, getattr(coordinator, "unique_id", "") or ""
        ),
        # What this Home Assistant has against what the panel needs, now and at
        # each change since the first day (see requirements.py).
        "requirements": requirements.as_dict() if requirements is not None else None,
        # And the panel's own side: software updates, values that are new, and
        # faults, each with when (see panel_timeline.py).
        "panel_timeline": timeline.as_dict() if timeline is not None else None,
        "last_update_success": coordinator.last_update_success,
        # Which kind of address this host connects on ("identity" or "rpa"),
        # learned from the first session that worked. Not identifying -- it
        # names a kind, not an address -- and it is what explains a host's
        # connect times (issue #13).
        "address_kind": coordinator.address_kind,
        # And which adapter the last session that came up ran over ("proxy" or
        # "local"). The pair is what tells a bond on one transport from a
        # session on the other, which is the open question in issue #13.
        "session_transport": coordinator.session_transport,
        "writes_unconfirmed": coordinator.writes_unconfirmed,
        "bus": bus_dict,
    }))

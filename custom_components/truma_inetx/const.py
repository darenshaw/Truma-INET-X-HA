"""Constants for the Truma iNet X (BLE) integration."""

from __future__ import annotations

import logging
from collections.abc import Iterable

DOMAIN = "truma_inetx"
LOGGER = logging.getLogger(__package__)

# Advertised local-name prefix used for discovery / manual matching. An iNet X
# Panel 2 still carries it -- "Truma iNetX-5770EB", measured in issue #6 -- so
# it survived a hardware generation that changed the advertised service UUID.
LOCAL_NAME_PREFIX = "Truma iNetX"

# Every Truma BLE UUID shares this base; only the first word varies. The panel
# this integration was written against advertises fc310000 and carries fc310002
# in its GATT table. An iNet X Panel 2 advertises fc310006 instead (issue #6),
# over the same fc314001-fc314004 characteristics.
#
# Matching the base rather than a list of numbers is the point. The list was
# written when nobody had seen the first word move; a Panel 2 moved it, and
# until a release added that one number the panel was heard by the proxy,
# reachable, and never offered -- indistinguishable, from outside, from not
# being heard at all. The base is Truma's own and cannot move without them
# abandoning their own UUID space, so a renumbered panel now needs no release.
TRUMA_UUID_BASE = "-f3b2-11e8-8eb2-f2801f1b9fd1"

# Not matched on, deliberately: Truma's assigned Bluetooth company identifier,
# 0x0c73 (3187, which is how Home Assistant renders it in diagnostics). The
# panel does advertise it -- payload 0000 idle, 0001 in add-device mode -- but
# it says *Truma*, not *panel*, and Truma sells other Bluetooth devices. It is
# still the fastest way to find a panel in a capture by hand.


def has_truma_uuid(service_uuids: Iterable[str]) -> bool:
    """Return True when any advertised UUID belongs to Truma's own space."""
    return any(uuid.lower().endswith(TRUMA_UUID_BASE) for uuid in service_uuids)


def looks_like_panel(name: str | None, service_uuids: Iterable[str]) -> bool:
    """Return True when this advertisement belongs to a Truma panel.

    Either test alone is evidence. They are not interchangeable: the service
    UUIDs ride in the advertisement proper and so survive passive scanning,
    while the local name lives in the scan response and needs an active scan.
    The name is also Truma's to change, and one of the two is all a panel in
    add-device mode may give us.

    Lives here, next to the constants, rather than in ``bt``: ``bus`` needs the
    same answer for its ``dump_bus`` scan and must not import Home Assistant.
    """
    if name and name.startswith(LOCAL_NAME_PREFIX):
        return True
    return has_truma_uuid(service_uuids)


# Manufacturer shown in the HA device registry.
MANUFACTURER = "Truma"
MODEL = "iNet X Panel"

# Repair-issue id raised when the panel is advertising and nothing can connect
# to it. Without it the failure is silent: the resolver only logs at debug
# level and entities sit unavailable with no clue why. It says nothing about
# which kind of adapter is missing -- Home Assistant picks among whatever can
# reach the panel, and the reason none can is the user's to find.
ISSUE_NO_ROUTE = "no_route"
# Raised beside the re-pair card when connects keep failing with the panel in
# range, saying what is known (issue #28). One per panel.
ISSUE_CANNOT_CONNECT = "cannot_connect_in_range"
# The only way to the panel is a Bluetooth proxy Home Assistant has lost.
ISSUE_PROXY_OFFLINE = "proxy_offline"


def cannot_connect_issue_id(panel: str) -> str:
    """The issue id for one panel, in the characters an id is safe in."""
    return ISSUE_CANNOT_CONNECT + "_" + "".join(
        c if c.isalnum() else "_" for c in panel.lower()
    )


def proxy_offline_issue_id(panel: str) -> str:
    """One per panel, named the way ``cannot_connect_issue_id`` names its own."""
    return cannot_connect_issue_id(panel).replace(
        ISSUE_CANNOT_CONNECT, ISSUE_PROXY_OFFLINE, 1
    )


# The id this issue had before it stopped being about proxies. Deleted once at
# startup so an issue raised by an older version does not linger with no
# translation behind it.
ISSUE_NO_PROXY_ROUTE_LEGACY = "no_proxy_route"
# Consecutive failed resolves before raising that issue. A single miss is
# normal -- an adapter can be busy mid-connect, or the panel between
# advertising intervals -- so warning on the first one would cry wolf.
NO_ROUTE_MISSES_BEFORE_WARNING = 3

# Whether entities are created only for hardware the bus has shown to exist
# (the default, see entity.async_add_rows), or for every row in the table.
# Off, each mapped parameter no device publishes gets an entity anyway, on a
# placeholder device that is never available -- so an owner can see
# everything the integration knows how to show and hide what they do not
# want, rather than guess at what an absent tank sensor would have offered.
CONF_DETECTED_ONLY = "detected_only"
DEFAULT_DETECTED_ONLY = True

# The address the placeholder device stands at. Not a bus address: nothing
# on the bus is ever filed under it, nothing is written to it, and its
# entities never become available.
DEV_NOT_DETECTED = 0xFFFE

# The placeholder entities are split by the kind of hardware that would
# publish them, so an owner without a Combi sees a "Truma Combi" device of
# always-unavailable entities and can hide it whole, rather than one long
# list. The names are plain hardware names; the model says "Placeholder" so
# the device page still tells it apart from a real one. Each group is a
# device of its own; only the device moves, never the entity: unique ids are built from
# DEV_NOT_DETECTED as before, and Home Assistant keeps an entity's id when its
# device changes. "other" keeps the old placeholder device's identifier, so an
# existing "Not detected" device is renamed rather than left behind empty.
#
# Each entry: group key -> (device name, model).
PLACEHOLDER_OTHER = "other"
PLACEHOLDER_GROUPS: dict[str, tuple[str, str]] = {
    "combi": ("Truma Combi", "Placeholder: Truma Combi / Aventa heating and hot water"),
    "power": (
        "Power unit",
        "Placeholder: Nordelettronica NE315, Schaudt EBL and other 12 V power units",
    ),
    "aircon": ("Air conditioner", "Placeholder: Truma Aventa and other air conditioners"),
    "water": ("Water tanks", "Placeholder: Fresh and grey water tank sensors"),
    "gas": ("Gas bottles", "Placeholder: Truma LevelControl gas bottle sensors"),
    PLACEHOLDER_OTHER: ("Other", "Placeholder: Mapped entities with no hardware on this bus"),
}

# Topic -> group; (topic, param) entries override the topic's group.
_PLACEHOLDER_TOPICS: dict[str, str] = {
    "AirHeating": "combi",
    "AirCirculation": "combi",
    "WaterHeating": "combi",
    "EnergySrc": "combi",
    "ErrorReset": "combi",
    "RoomClimate": "combi",
    "L1Bat": "power",
    "VBat": "power",
    "BatteryMngmt": "power",
    "PowerSupply": "power",
    "LinePower": "power",
    "AirCooling": "aircon",
    "AirDehumid": "aircon",
    "AmbientLight": "aircon",
    "FreshWater": "water",
    "GreyWater": "water",
    "GasBtl": "gas",
    "BluetoothDevice": "gas",
}
_PLACEHOLDER_PARAMS: dict[tuple[str, str], str] = {
    ("System", "Plugged"): "combi",
    ("System", "FlameStatus"): "combi",
    ("Switches", "Active"): "power",
    ("Switches", "FreshWaterPump"): "water",
    ("Switches", "InternalLights"): "power",
    ("Switches", "ExternalLights"): "power",
    ("Switches", "GWHeatingMode"): "water",
}


def placeholder_group(topic: str, param: str) -> str:
    """The placeholder device a stand-in for this parameter goes on."""
    return _PLACEHOLDER_PARAMS.get(
        (topic, param), _PLACEHOLDER_TOPICS.get(topic, PLACEHOLDER_OTHER)
    )

# The topic the panel publishes its six timer slots under. Its entities sit on
# their own "Timers (iNet X)" device rather than on the panel.
TIMER_TOPIC = "TimerConfig"

# Entry ids whose next unload must close the link rather than keep it over the
# reload: the config flow adds one before it pairs (see __init__._async_park).
CLOSE_ON_UNLOAD = "close_on_unload"

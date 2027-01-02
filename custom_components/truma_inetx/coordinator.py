"""Coordinator for the Truma iNet X (BLE) integration.

Owns the shared :class:`Bus` and a background session that connects to the
panel over HA's Bluetooth stack, runs the register/subscribe/identity/
param-discovery startup, and files every notification under the device that
sent it. Reconnects with backoff on drop.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import TYPE_CHECKING

from bleak_retry_connector import BleakClientWithServiceCache
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from . import session
from .ble import TrumaBleClient, close_link, device_from_bluez
from .bt import (
    ADDR_IDENTITY,
    address_kind,
    async_panel_advertising,
    async_panel_rssi_at,
    async_panel_signal,
    async_resolve_device,
    async_track_panel_heard,
    async_wait_until_heard,
)
from .bus import ActiveState, Bus, Device
from .history import (
    CONNECT_FAILED,
    CONNECTED,
    DISCONNECTED,
    NO_ROUTE,
    PROXY_OFFLINE,
    REPAIR_ASKED,
    SESSION_RESTARTED,
    ConnectionHistory,
    HistoryKeeper,
    slots_for_record,
)
from .proxies import (
    async_holder_label,
    async_offline_only,
    async_proxies_online,
    async_proxy_version,
)
from .slots import async_scanner_name, async_slot_uses
from .const import (
    CONF_DETECTED_ONLY,
    DEFAULT_DETECTED_ONLY,
    DEV_NOT_DETECTED,
    PLACEHOLDER_GROUPS,
    PLACEHOLDER_OTHER,
    DOMAIN,
    ISSUE_CANNOT_CONNECT,
    ISSUE_NO_PROXY_ROUTE_LEGACY,
    ISSUE_NO_ROUTE,
    ISSUE_PROXY_OFFLINE,
    LOGGER,
    MANUFACTURER,
    MODEL,
    NO_ROUTE_MISSES_BEFORE_WARNING,
    cannot_connect_issue_id,
    proxy_offline_issue_id,
)
from .truma.const import DEV_BLE_MGMT, DEV_PANEL
from .truma.protocol import build_write_frame

if TYPE_CHECKING:
    from .panel_timeline import PanelTimeline
    from .requirements import RequirementsWatch

type TrumaConfigEntry = ConfigEntry[TrumaCoordinator]

# Names for bus addresses whose function is known but which publish no
# Identify.Name of their own.
#
# Consulted only *after* the bus's own name, so nothing that names itself can
# be mislabelled by this -- which is the whole reason it is safe, because
# 0x06 is a class the gas-bottle sensors share and they do name themselves.
# It is not a class-to-product mapping: those are unverifiable (a Dometic roof
# air conditioner and a Schaudt electrical block share a class), whereas this
# address is the panel's own Bluetooth side and is already named in
# DEVICE_SEED for the same reason.
_KNOWN_NAMES = {DEV_BLE_MGMT: "Bluetooth management"}

# Whether this Home Assistant hangs a device off its hub by the hub's registry
# id rather than by its identifiers.
#
# ``via_device`` is deprecated as of 2026.8 and stops working in 2027.8;
# ``via_device_id`` replaced it. Asked of the type rather than of the version
# number, because the question is exactly "does this DeviceInfo take that
# key" -- and an older one does not merely ignore it, it rejects the device
# info whole and leaves the vehicle with no devices at all.
_VIA_DEVICE_ID = "via_device_id" in DeviceInfo.__annotations__


def _with_hub(coordinator: TrumaCoordinator, **fields) -> DeviceInfo:
    """Build a DeviceInfo hung off the panel, by whichever key this HA takes.

    The link is passed when the device info is built rather than set on it
    afterwards: from 2026.12 a DeviceInfo is a dataclass, and setting it like
    a dict (``info["via_device_id"] = ...``) is deprecated and stops working
    in 2027.12. Keyword arguments work on both shapes -- the dataclass and the
    TypedDict older versions still have.
    """
    if _VIA_DEVICE_ID and coordinator.hub_device_id is not None:
        fields["via_device_id"] = coordinator.hub_device_id
    else:
        fields["via_device"] = (DOMAIN, coordinator.unique_id)
    return DeviceInfo(**fields)


def _versions(device: Device | None) -> dict[str, str]:
    """The versions a device has published, as DeviceInfo fields.

    One it has not published is left out rather than passed as None: a device
    is registered again at every start, before the panel has spoken, and a
    None there would blank the version Home Assistant already shows.
    """
    if device is None:
        return {}
    versions = {"sw_version": device.firmware, "hw_version": device.hardware}
    return {key: value for key, value in versions.items() if value is not None}


def device_info_fields(info: DeviceInfo) -> dict:
    """The fields a DeviceInfo has set, as a plain dict, on any HA version.

    Reading a dataclass DeviceInfo like a dict (``info.get("name")``) is
    deprecated and stops working in 2027.12; ``as_dict()`` is its replacement.
    Older versions have no ``as_dict`` because their DeviceInfo is a dict.
    """
    as_dict = getattr(info, "as_dict", None)
    return as_dict() if as_dict is not None else info


def registry_device(
    registry: dr.DeviceRegistry, identifier: tuple[str, str], config_entry_id: str
) -> dr.DeviceEntry | None:
    """Look a device up by one identifier, owned by this config entry.

    ``async_get_device`` is deprecated from 2026.12 and stops working in
    2027.8, because identifiers are no longer unique across config entries.
    ``async_get_device_by_identifier`` replaced it; an older HA lacks it, so
    fall back there.
    """
    by_identifier = getattr(registry, "async_get_device_by_identifier", None)
    if by_identifier is not None:
        return by_identifier(identifier, config_entry_id)
    return registry.async_get_device(identifiers={identifier})

# Reconnect backoff. Start quick (a healthy link that just dropped should come
# back fast) and grow exponentially to a cap when the panel stays unreachable,
# so an out-of-range/unbonded device does not hammer — and monopolize — the
# shared Bluetooth adapter. The delay resets after any session that connected.
_RECONNECT_DELAY_BASE = 15  # seconds
# Keep the cap short. A dial that times out is not the end of the story on a
# host without address resolution: the kernel keeps trying and the link can
# come up seconds after we gave up, owned by nobody -- and a panel that thinks
# it has a central stops advertising, so the longer we wait the deeper that
# hole gets. Retrying soon is what re-attaches to such a link.
_RECONNECT_DELAY_MAX = 45  # seconds
# A healthy panel pushes frames every few seconds. If a connection goes quiet
# for this long the link is wedged (half-open, or a ghost the proxy has not
# noticed): drop it and reconnect rather than sit "connected" forever with
# stale data. This is what recovers the session without a manual power-cycle.
_DATA_STALL_TIMEOUT = 90  # seconds
# ...but a healthy panel does not always push. It sends what changes, and an
# Alde Compact behind one, heater off, left it silent long enough to trip the
# watchdog every 90 s. So a link quiet for this long is asked a question first
# (session.keep_alive), and an acknowledged answer counts as a frame.
_KEEPALIVE_AFTER = 45  # seconds
# ...and the same question for the startup that runs before that watchdog does.
# Startup is the only part of a session with no deadline of its own: every step
# in it waits on the panel, and the watchdog above only starts once all of them
# have finished. Measured on the van, a healthy startup takes about 25 s from
# the link coming up to parameter discovery finishing, so this is four times
# the longest one seen and is not a latency budget -- it is the backstop for a
# step that hangs in a way its own timeout does not cover, so that the session
# ends and is retried instead of sitting "connected" and delivering nothing.
_STARTUP_TIMEOUT = 120  # seconds

# A session that fails on a link that is still up -- a stall, a startup that
# never finished, a send whose acknowledgement went missing -- is restarted on
# that same link before anything is closed. Closing the link is what makes the
# panel refuse every new connection until it is power-cycled: measured on a
# Combi 4 over a proxy, over and over (rpodgorny/hass-truma-inetx PR 60, where
# this comes from), and the reason the ESPHome component for this
# panel never closes a working link itself, restarting its session over the
# radio link instead. A protocol that went wrong is restarted at the protocol.
#
# Twice, then the old way. A link that takes nothing will fail both restarts
# in under a minute (registration times out, or the first write does), and the
# session then closes and reconnects exactly as it always did -- so the worst
# case costs that minute, while the common case keeps the panel answering.
_IN_LINK_RESTARTS_MAX = 2
# How long to let a restarted session's predecessor finish talking before the
# transport state is wiped. Ready and DataAck carry no transfer identity, so a
# late reply has to land while nothing is waiting for one; this is the ack
# timeout the transport itself uses, with room to spare.
_IN_LINK_SETTLE = 4  # seconds
# A restarted session that then runs this long has proved the restart worked,
# so a later failure on the same link starts the count from zero again rather
# than being held against the one that was recovered from.
_IN_LINK_HEALTHY = 600  # seconds

# Poll mode: 0 keeps the link open (the default and what most people want --
# state arrives the instant the panel changes it). A non-zero interval connects,
# takes a reading and hangs up again, which matters when the adapter's
# connection slots are contended: a held link occupies one permanently, and on a
# single dongle shared with other devices that can starve them out entirely
# (van 2026-08-20: the DC-DC charger lost its slot and went unavailable).
#
# Seconds, not minutes: a minute is already coarse next to a poll that takes
# only a few seconds, and the interesting settings are near the bottom of the
# range. The delay is applied *after* a poll finishes, so a short interval
# cannot make polls overlap -- it just leaves less idle time between them.
CONF_POLL_INTERVAL = "poll_interval_seconds"
DEFAULT_POLL_INTERVAL = 0


# In poll mode, stop waiting once the panel has been quiet this long -- its
# startup burst arrives in one go, so silence means the reading is complete.
_POLL_QUIET = 4  # seconds
# ...but never hold the link longer than this, however chatty the panel is.
_POLL_MAX_DWELL = 40  # seconds
# A write in poll mode has to wait for a whole connect plus startup handshake
# (~20 s measured), so allow generously more than that before giving up.
_WRITE_CONNECT_TIMEOUT = 75  # seconds
# How long a write may take to show up in what the device publishes. A write
# is only *applied* when the owning device republishes the value; the 0xF001
# DataAck is a transport ack with no transfer identity and is returned for any
# well-formed frame, including ones whose payload the panel holds back.
#
# The wait is not a verdict, only how long to look before saying "not published
# yet". Measured upstream (0.10.0b4): a healthy republish arrives in 0.25-0.30 s, while a
# deferred write turns up in 9.4 s, 3.5, 4.9, 9.7 or ~13 minutes -- so no
# timeout can decide whether a write landed, and one long enough to try would
# hold a service call for minutes. 5 s is ~17x the healthy case: enough to keep
# the report honest, short enough not to stall the caller.
_WRITE_CONFIRM_TIMEOUT = 5.0  # seconds

# Silence long enough to call the panel gone. Its adverts come every second or
# so; a minute of nothing is a panel switched off or out of range, and the
# first advert after that is worth an immediate attempt rather than the rest
# of the backoff (WomoNET/ha-truma-inetx).
_PANEL_GONE_AFTER = 60  # seconds
# Failed connects in a row, with the panel advertising the whole time, before
# Home Assistant asks for the pairing to be redone. The panel keeps about four
# bonds and drops the oldest when a phone is added, which looks exactly like
# this; transient slot and route trouble clears long before this many.
_FAILURES_BEFORE_REPAIR = 8
# Failed attempts in a row with the proxy offline before saying so: a proxy
# that restarts is back sooner than this.
_FAILURES_BEFORE_PROXY_OFFLINE = 3

# The type-105 "is this running" parameters (see bus.ActiveState). Switching
# one on is answered with ACTIVE or with IDLE -- a Combi switching hot water on
# reports IDLE ("ready") first, and only then accepts a temperature step
# (WomoNET/ha-truma-inetx, verified on a Combi 6). Either answer means the
# write landed; waiting for ACTIVE alone timed out and ended the session.
_ACTIVE_FAMILY = frozenset(
    {
        ("AirHeating", "Active"),
        ("AirCooling", "Active"),
        ("AirCirculation", "Active"),
        ("WaterHeating", "Active"),
    }
)


def _landed_values(topic: str, param: str, value: int) -> frozenset[int]:
    """The published values that prove a write of ``value`` was applied."""
    if (topic, param) in _ACTIVE_FAMILY and value == ActiveState.ACTIVE:
        return frozenset({ActiveState.ACTIVE, ActiveState.IDLE})
    return frozenset({value})
# How long a stop waits for the session task to end before cancelling it. The
# loop's own waits all watch the stop event, so this is only ever spent on a
# task parked inside a connect attempt -- and it is spent by Home Assistant
# unloading the config entry, which is why it is short rather than generous.
_SESSION_EXIT_TIMEOUT = 5.0  # seconds
_STORAGE_VERSION = 1

# How long after a frame to write the bus snapshot to disk. Frames arrive in
# bursts of dozens; one write per burst is plenty for a snapshot whose only
# job is to say what exists after a restart.
_BUS_SAVE_DELAY = 60  # seconds

# How often to ask the on-demand sensors for a fresh measurement while the
# link is held open (see session.request_measurements for why asking is needed
# at all). A minute is what the reporter's own build used, which is the only
# cadence anyone has run against the hardware; it is also about as often as a
# tank level can meaningfully change, and it costs two frames.
#
# In poll mode this is not used: every poll re-runs startup, which asks once,
# so the reading is as fresh as the poll it came with.
_MEASURE_INTERVAL = 60  # seconds


class TrumaCoordinator(DataUpdateCoordinator[Bus]):
    """Hold the panel's bus and run the live BLE session."""

    config_entry: TrumaConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: TrumaConfigEntry,
        address: str,
        initial_client: BleakClientWithServiceCache | None = None,
    ) -> None:
        """Initialize the coordinator (push model, no polling interval).

        ``initial_client`` is a live, encrypted connection handed off from a
        just-completed pairing; the first session adopts it instead of
        reconnecting (which wedges the just-bonded RPA). Consumed once.
        """
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {address}",
            update_interval=None,
        )
        self.address = address
        self._initial_client = initial_client
        # Stable identity for entity/device unique IDs. The BLE address rotates
        # (resolvable private address), so it must NOT be used as identity.
        self.unique_id = entry.unique_id or address
        # The device registry's own id for the panel, filled in by setup once
        # it has registered it (see __init__.py). None until then, and on any
        # Home Assistant too old to want it.
        self.hub_device_id: str | None = None
        # Home Assistant timers (timers.py), set once setup reaches them.
        self.timers = None
        self._bus = Bus()
        self._client: TrumaBleClient | None = None
        self._session_task: asyncio.Task[None] | None = None
        self._identity: dict | None = None
        # Loop-clock timestamp of the last frame received; drives the stall
        # watchdog in the hold loop. Set on connect, refreshed on every frame.
        self._last_frame: float = 0.0
        # RPA addresses that failed to establish a connection, so the resolver
        # rotates to another advertised address instead of hammering a dead one
        # (see the phantom-RPA explanation in bt.async_resolve_device).
        # Cleared on a successful connection and when it would block every
        # candidate, so a transiently-bad address gets retried later.
        self._avoid: set[str] = set()
        # Address of the most recent connection attempt, so _run knows which
        # one to blame if the attempt fails.
        self._last_addr: str | None = None
        # Which kind of address (identity vs rotating RPA) the panel last
        # answered on, persisted with the identity. Hosts differ in which one
        # works -- it depends on their kernel and controller, not on anything
        # we can see -- so let the host prove its own answer once instead of
        # walking the addresses that never work on every single connect
        # (issue #13). ``None`` until a session has proved something.
        self._address_kind: str | None = None
        # The kind the current attempt is dialling, and whether the memory
        # above just failed us (in which case the next attempt tries the other
        # kind -- see _prefer_identity).
        self._last_kind: str | None = None
        self._kind_stale = False
        # Which transport carried the last session that came up ("proxy" or
        # "local"), for diagnostics only. Not persisted and never dialled on:
        # HA re-scores the paths at every connect, so last session's transport
        # predicts nothing about the next one (issue #13).
        self._session_transport: str | None = None
        # Whether the current attempt ever reached "connected and subscribed".
        # A link that dropped after hours of good service says nothing about
        # which address kind is right, so only failures before that flip the
        # memory.
        self._session_ok = False
        # Consecutive resolves that found the panel advertising with nothing
        # able to connect to it. Debounces the repair issue (see
        # _async_note_no_route).
        self._no_route_misses = 0
        # The last few connects, drops and failed attempts, kept whether or
        # not debug logging is on, for the diagnostics download and the
        # diagnostic sensors (issue #28). Recording never touches the link.
        self.history = ConnectionHistory()
        self._history_keeper = HistoryKeeper(hass, entry.entry_id, self.history)
        # Set by __init__.py: what this Home Assistant has against what the
        # panel needs, which counts connects and drops towards each setup.
        self.requirements: RequirementsWatch | None = None
        # Set by __init__.py too: what changed on the panel, and when.
        self.timeline: PanelTimeline | None = None
        self._store: Store = Store(hass, _STORAGE_VERSION, f"{DOMAIN}_{entry.entry_id}")
        # Everything the store holds: the app identity plus our own
        # bookkeeping. Kept whole so a save never drops a key it did not know.
        self._stored: dict = {}
        self._stop = False
        # Connect failures in a row while the panel was advertising (see
        # _FAILURES_BEFORE_REPAIR), and when it was last heard at all.
        self._failures_in_range = 0
        self._failures_proxy_offline = 0
        self._last_heard: float | None = None
        # Set on stop to interrupt the reconnect wait immediately (so unload is
        # not blocked for up to the full backoff delay).
        self._stop_event = asyncio.Event()
        # Poll mode: a write cannot wait for the next scheduled poll, so it
        # nudges the loop awake and holds the link open until it has been sent.
        self._wake_event = asyncio.Event()
        self._connected_event = asyncio.Event()
        self._writes_pending = 0
        # Set while this coordinator is closing a link itself, so the link's
        # disconnect callback can tell our own close from one that came from
        # outside -- the one question every "it dropped again" report turns on,
        # and one nothing in the log used to answer.
        self._closing_link = False
        # Why the session that is ending ended, in words, for the line that
        # says the link is being closed. None while a session is running.
        self._end_reason: str | None = None
        # Writes the panel acknowledged and had not published within
        # _WRITE_CONFIRM_TIMEOUT. In the diagnostics download.
        self._writes_unconfirmed = 0
        self._detected_only = bool(
            entry.options.get(CONF_DETECTED_ONLY, DEFAULT_DETECTED_ONLY)
        )

    async def _async_update_data(self) -> Bus:
        """Return the shared bus (updated by BLE notifications)."""
        return self._bus

    def _async_note_no_route(self) -> None:
        """Warn the user when the panel is audible but nothing can connect.

        The panel uses a rotating private address, and it only answers a
        connect that puts its current address on air. Whether a given adapter
        does that is a property of the host: a controller with LL Privacy and
        the panel's key in its resolving list does it, a kernel below 6.19 does
        it in software, an ESPHome proxy's controller does it. A host where
        none of them applies pairs once and then never reconnects, which looks
        like a broken integration rather than a Bluetooth setup that cannot
        serve this panel. Say so instead of failing silently.

        What to *do* about it is deliberately not prescribed here beyond the
        facts: this integration does not choose the adapter -- Home Assistant
        scores every path it has and picks -- so it is in no position to say
        which piece of the user's setup is the wrong one.
        """
        if not async_panel_advertising(self.hass, self.unique_id):
            # We cannot hear the panel at all -- off, asleep or out of range.
            # That is a different fault with different advice, so stay quiet
            # and do not let it count towards the warning either.
            return
        if async_offline_only(self.hass):
            # Heard is only what the proxy said before it went away. Nothing is
            # wrong with the Bluetooth; see _async_note_proxy_offline.
            return
        self._no_route_misses += 1
        if self._no_route_misses != NO_ROUTE_MISSES_BEFORE_WARNING:
            # Fires exactly once on the way up, so repeated failures do not
            # re-create the issue and re-notify every reconnect attempt.
            return
        LOGGER.warning(
            "Truma %s is advertising but nothing Home Assistant can reach it "
            "with is able to connect",
            self.unique_id,
        )
        self._record(NO_ROUTE, with_slots=True)
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            ISSUE_NO_ROUTE,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_NO_ROUTE,
            learn_more_url=(
                "https://github.com/darenshaw/truma-inet-x-ha"
                "/blob/main/docs/connectivity.md"
            ),
        )

    @property
    def _cannot_connect_issue_id(self) -> str:
        """One issue per panel: two vans on one Home Assistant are two faults."""
        return cannot_connect_issue_id(self.unique_id)

    def _async_raise_cannot_connect(self) -> None:
        """Say in plain words why the re-pair card has appeared (issue #28).

        Home Assistant titles the re-pair card "Authentication expired", which
        reads like a password problem. This issue sits beside it with what we
        actually know: the panel is heard, how strongly, and whether the
        adapter or proxy has a free connection. The re-pair card stays, because
        it is the button that pairs again.
        """
        try:
            uses = async_slot_uses(self.hass)
            source, rssi = async_panel_signal(self.hass, self.unique_id)
            self._record(REPAIR_ASKED, rssi=rssi, slots=self._slot_record(uses))
            full = [use for use in uses if use.free == 0]
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                self._cannot_connect_issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_CANNOT_CONNECT,
                translation_placeholders={
                    "name": self.unique_id,
                    "rssi": f"{rssi} dBm" if rssi is not None else "unknown",
                    "heard_by": async_scanner_name(source) or "unknown",
                    "slots": "; ".join(use.describe() for use in uses)
                    or "not reported",
                    "full": "Yes: " + ", ".join(use.name for use in full)
                    if full
                    else "No",
                },
                learn_more_url=(
                    "https://github.com/darenshaw/truma-inet-x-ha"
                    "/blob/main/docs/connectivity.md"
                ),
            )
        except Exception:  # noqa: BLE001 - an explanation, never a fault
            LOGGER.debug("Truma %s: could not raise the issue", self.unique_id, exc_info=True)

    def _async_note_proxy_offline(self) -> bool:
        """Whether the only way to the panel is a proxy that is offline.

        Says so in a repair, and keeps the re-pair card away: on a tester's van
        the proxy dropped off Home Assistant, and minutes later he was asked to
        pair again a panel that had nothing wrong with it.
        """
        proxies = async_offline_only(self.hass)
        if not proxies:
            self._async_clear_proxy_offline()
            return False
        self._failures_proxy_offline += 1
        if self._failures_proxy_offline == _FAILURES_BEFORE_PROXY_OFFLINE:
            LOGGER.warning(
                "Truma %s can't be reached: the Bluetooth proxy %s is offline",
                self.unique_id,
                ", ".join(proxies),
            )
            self._record(PROXY_OFFLINE, proxies=proxies)
            try:
                ir.async_create_issue(
                    self.hass,
                    DOMAIN,
                    proxy_offline_issue_id(self.unique_id),
                    is_fixable=False,
                    severity=ir.IssueSeverity.WARNING,
                    translation_key=ISSUE_PROXY_OFFLINE,
                    translation_placeholders={
                        "name": self.unique_id,
                        "proxies": ", ".join(proxies),
                    },
                    learn_more_url=(
                        "https://github.com/darenshaw/truma-inet-x-ha"
                        "/blob/main/docs/connectivity.md"
                    ),
                )
            except Exception:  # noqa: BLE001 - an explanation, never a fault
                LOGGER.debug("Truma: could not raise the issue", exc_info=True)
        return True

    def _async_clear_proxy_offline(self) -> None:
        self._failures_proxy_offline = 0
        try:
            ir.async_delete_issue(
                self.hass, DOMAIN, proxy_offline_issue_id(self.unique_id)
            )
        except Exception:  # noqa: BLE001
            pass

    def _async_clear_cannot_connect(self) -> None:
        try:
            ir.async_delete_issue(self.hass, DOMAIN, self._cannot_connect_issue_id)
        except Exception:  # noqa: BLE001
            LOGGER.debug("Truma %s: could not clear the issue", self.unique_id, exc_info=True)

    def _slot_record(self, uses: list) -> list | None:
        """The connections in use, with what is holding each of them."""
        return slots_for_record(
            uses,
            async_holder_label(self.hass, self.unique_id, self.history.panel_addresses),
        )

    def _record(self, kind: str, *, with_slots: bool = False, **fields) -> None:
        """Add to the connection history and refresh the diagnostic sensors.

        Never raises and never waits: whatever goes wrong here costs the
        record, not the session.
        """
        try:
            if with_slots and "slots" not in fields:
                fields["slots"] = self._slot_record(async_slot_uses(self.hass))
                # A proxy that went off the network takes its links with it.
                fields["proxies_online"] = async_proxies_online(self.hass)
            if "rssi" not in fields:
                _source, fields["rssi"] = async_panel_signal(self.hass, self.unique_id)
            self.history.record(kind, **fields)
            self._history_keeper.schedule_save()
        except Exception:  # noqa: BLE001
            LOGGER.debug("Truma %s: could not record %s", self.unique_id, kind, exc_info=True)
            return
        try:
            if self.requirements is not None and kind in (CONNECTED, DISCONNECTED):
                self.requirements.note_connection(kind == CONNECTED, fields.get("via"))
        except Exception:  # noqa: BLE001
            pass
        try:
            self.async_update_listeners()
        except Exception:  # noqa: BLE001
            pass

    def _record_connected(self, client) -> None:
        """A session came up: say over what, then clear the explanation.

        Both the name and the signal are the carrying adapter's. The one that
        hears the panel best is often another: on the van a USB adapter held
        the link while the record named the proxy with the stronger signal.
        Where Home Assistant does not say, record "proxy" or "local" rather
        than guess at a name.
        """
        try:
            transport = getattr(client, "transport", None)
            source = getattr(getattr(client, "link_scanner", None), "source", None)
            rssi = (
                async_panel_rssi_at(self.hass, self.unique_id, source)
                if source
                else None
            )
            self._record(
                CONNECTED,
                via=async_scanner_name(source) or transport,
                transport=transport,
                esphome_version=async_proxy_version(self.hass, source),
                address_kind=self._last_kind,
                rssi=rssi,
            )
        except Exception:  # noqa: BLE001
            pass
        self._async_clear_cannot_connect()
        self._async_clear_proxy_offline()

    def _record_round_end(self, connected: bool, failure: str | None) -> None:
        """How one round of the session loop ended, for the history.

        A round whose session came up and then ended is a disconnect, with the
        reason the session gave; a planned end (a stop, a finished poll) is not
        a fault and is not recorded. A round that never got a session up is a
        failed connect, with the proxy's slots at that moment.
        """
        try:
            if self._session_ok:
                if self._stop or (connected and self.poll_interval):
                    return
                reason = (self._end_reason or failure or "the session ended").removeprefix(
                    f"Truma {self.unique_id}: "
                )
                self._record(DISCONNECTED, reason=reason, with_slots=True)
            elif failure is not None and not self._stop:
                self._record(
                    CONNECT_FAILED,
                    error=failure.removeprefix(f"Truma {self.unique_id}: "),
                    with_slots=True,
                )
        except Exception:  # noqa: BLE001
            pass

    def _async_clear_no_route(self) -> None:
        """Reset the miss counter and drop the issue if it was raised."""
        self._no_route_misses = 0
        ir.async_delete_issue(self.hass, DOMAIN, ISSUE_NO_ROUTE)
        # An issue this integration raised under the old id would otherwise
        # outlive the rename, showing the user a card with no text behind it.
        ir.async_delete_issue(self.hass, DOMAIN, ISSUE_NO_PROXY_ROUTE_LEGACY)

    async def async_start(self) -> None:
        """Load identity and launch the background BLE session."""
        await self._load_stored_state()
        await self._history_keeper.async_load()
        # Kept so async_stop can end the session itself. Not the entry's own
        # background task: Home Assistant cancels those on every unload, and
        # over a reload the session carries on (see __init__._async_park).
        self._session_task = self.hass.async_create_background_task(
            self._run(), name=f"{DOMAIN} session {self.address}"
        )
        self._async_watch_adverts()

    @callback
    def async_resume(self) -> None:
        """Take up again after a reload that left the session running.

        What an unload undid, and what a new coordinator would have read
        afresh from the options. The session itself never noticed.
        """
        self._detected_only = bool(
            self.config_entry.options.get(CONF_DETECTED_ONLY, DEFAULT_DETECTED_ONLY)
        )
        self._async_watch_adverts()

    @callback
    def _async_watch_adverts(self) -> None:
        self.config_entry.async_on_unload(
            async_track_panel_heard(self.hass, self.unique_id, self._on_panel_heard)
        )

    @callback
    def _on_panel_heard(self) -> None:
        """Retry at once when a panel that had gone quiet is heard again.

        Only on the return: waking on every advert would undo the backoff
        that keeps an unreachable panel from monopolizing the adapter.
        """
        now = asyncio.get_running_loop().time()
        last, self._last_heard = self._last_heard, now
        if self._stop or self._connected_event.is_set():
            return
        if last is not None and now - last > _PANEL_GONE_AFTER:
            LOGGER.debug("Truma %s heard again; reconnecting now", self.unique_id)
            self._wake_event.set()

    async def async_stop(self) -> None:
        """Stop the session and close every link this coordinator holds.

        The order is the fix for an entry that reloads into nothing. A task
        cancelled mid-flight cannot run its own teardown -- the first ``await``
        in its ``finally`` raises ``CancelledError`` straight away -- so
        anything it still held is left connected, feeding a coordinator that
        has stopped and holding one of the panel's ~4 connection slots. Home
        Assistant cancels the entry's background tasks itself, right after
        async_unload_entry returns, so unless the task is ended *here* that
        cancellation is what ends it, at the one moment we can no longer close
        what it was holding.

        So: stop the task and wait for it, and only then disconnect. Every
        await below is bounded, because this is awaited by the unload itself
        and a hang here is an entry that never comes back.
        """
        self._stop = True
        self._stop_event.set()
        await self._stop_session_task()
        await self._disconnect_client()
        await self._release_initial_client()
        await self._history_keeper.async_flush()

    async def _stop_session_task(self) -> None:
        """End the background session, cancelling it if it will not end.

        ``_stop`` and the stop event are already set, and every wait in the
        session loop watches one of them, so the ordinary path here is a few
        milliseconds. What needs the bound is a task parked inside a connect
        attempt: bleak's establish_connection can sit for tens of seconds, and
        the unload is waiting on this.
        """
        task = self._session_task
        self._session_task = None
        if task is None or task.done():
            return
        try:
            await asyncio.wait_for(task, _SESSION_EXIT_TIMEOUT)
        except TimeoutError:
            # wait_for has cancelled it and waited for the cancellation to
            # land. Say so: a link the task was still establishing is one
            # nothing can close afterwards, and this line is the only way to
            # tell that case apart later.
            LOGGER.warning(
                "Truma %s: the session did not stop within %ss and was "
                "cancelled; a link it was still opening may stay up until the "
                "panel drops it",
                self.unique_id,
                _SESSION_EXIT_TIMEOUT,
            )
        except asyncio.CancelledError:
            if not task.cancelled():
                # Not the session's cancellation but our own: something is
                # cancelling the unload that called this. Swallowing it would
                # hide that from Home Assistant, which is worse than the links
                # this leaves behind -- and the panel drops those in its own
                # time.
                raise
            LOGGER.debug("Truma %s: session task was already cancelled", self.unique_id)
        except Exception as exc:  # noqa: BLE001 - teardown must not raise
            LOGGER.debug("Truma %s session task ended: %s", self.unique_id, exc)

    async def _release_initial_client(self) -> None:
        """Close a handed-off pairing link that no session ever adopted.

        The config flow hands its live, encrypted connection to setup instead
        of letting the session reconnect, because reconnecting is what wedges
        the just-bonded RPA. Between setup and the first connect attempt this
        coordinator is the only thing holding that link, and an entry reloaded
        in that window -- enabling or disabling one entity is enough, Home
        Assistant reloads on that by itself -- used to drop the reference with
        the link still up.
        """
        client = self._initial_client
        self._initial_client = None
        if client is None:
            return
        LOGGER.debug(
            "Truma %s: closing the handed-off pairing link, never adopted",
            self.unique_id,
        )
        await close_link(client, self.unique_id)

    async def _disconnect_client(self, reason: str | None = None) -> None:
        """Disconnect and drop the current BLE client, best effort.

        Frees the connection slot on whichever adapter or proxy carried it,
        so the next attempt starts clean.

        ``reason`` is said out loud when there is still a live link to close,
        because this is the one place a link gets closed *by us* -- and a
        closed link is what the panel answers by refusing every reconnect
        until it is power-cycled. A log that cannot say whether we closed it or
        something else did cannot say what to fix. Closing because Home
        Assistant is stopping or a poll is done is the plan, so that is info;
        any other reason is a session that failed, so that is a warning.
        """
        client = self._client
        self._client = None
        if client is None:
            LOGGER.debug("Truma %s: no live BLE link to close", self.unique_id)
            return
        if reason is None and self._stop:
            reason = "the integration is stopping"
        if getattr(client, "link_up", False):
            planned = reason is None or reason in (
                "the integration is stopping",
                "the poll is complete",
            )
            LOGGER.log(
                logging.INFO if planned else logging.WARNING,
                "Truma %s: closing the BLE link (%s, %s)",
                self.unique_id,
                (reason or "session ended").removeprefix(f"Truma {self.unique_id}: "),
                client.transport or "unknown transport",
            )
        self._closing_link = True
        try:
            await client.disconnect()
            LOGGER.debug("Truma %s: BLE link closed cleanly", self.unique_id)
        except Exception as exc:  # noqa: BLE001 - teardown must not raise
            LOGGER.debug("Truma %s disconnect: %s", self.unique_id, exc)
        finally:
            self._closing_link = False

    @callback
    def _on_link_dropped(self, _client: object) -> None:
        """Say so when the link goes away and it was not us who closed it.

        bleak calls this for every disconnect, our own included, which is what
        ``_closing_link`` is for. What is left is a link closed from outside:
        the ESPHome proxy restarting or losing its API connection to Home
        Assistant (a proxy holds no link without one), the panel dropping it,
        or the radio between them. Which of those it was is not something the
        link can tell us; what this line adds is *that* it was one of them,
        and when, and how long the panel had been quiet before -- which,
        next to the proxy's own uptime and Wi-Fi sensors, usually is enough.
        """
        if self._closing_link or self._stop:
            return
        client = self._client
        quiet = (
            self.hass.loop.time() - self._last_frame if self._last_frame else None
        )
        LOGGER.warning(
            "Truma %s: the BLE link was closed from outside -- by the %s, the "
            "panel or the radio between them, not by this integration (%s)",
            self.unique_id,
            "ESPHome proxy"
            if client is not None and client.transport == "proxy"
            else "Bluetooth adapter",
            f"last frame {quiet:.0f}s ago"
            if quiet is not None
            else "no frame received on it yet",
        )
        self._end_reason = "the link was closed from outside"

    async def _load_stored_state(self) -> None:
        """Load the persisted app identity and address-kind memory.

        The identity is created and stored on first run; the memory is written
        only once a session has proved one (see _remember_address_kind), so it
        is absent on a fresh install and the resolver keeps its default order.
        """
        data = await self._store.async_load()
        if not data:
            data = {
                "muid": str(uuid.uuid4()).upper(),
                "uuid": str(uuid.uuid4()).lower(),
                "username": "Home Assistant",
            }
            await self._store.async_save(data)
        self._stored = data
        # Hand the protocol only what it writes to the panel: the stored blob
        # also carries our own bookkeeping, which is none of its business.
        self._identity = {
            key: data[key] for key in ("muid", "uuid", "username") if key in data
        }
        self._address_kind = data.get("address_kind")
        self._restore_bus(data.get("bus"))

    def _restore_bus(self, snapshot: dict | None) -> None:
        """Seed the bus with what the panel said in an earlier session.

        Entities are built from the bus (see entity.async_add_rows), so a
        Home Assistant that starts while the vehicle is out of range or
        switched off would otherwise build none at all: every card on the
        dashboard turns into "entity not found" until the panel is heard
        again. Restoring the last known devices lets the same entities, with
        the same ids, be created at startup and sit unavailable -- the link is
        down, so ``connected`` stays False -- until a session brings fresh
        values in over the top of these.
        """
        if not isinstance(snapshot, dict):
            return
        try:
            for key, record in (snapshot.get("devices") or {}).items():
                device = self._bus.device(int(key, 16))
                device.params.update(record.get("params") or {})
                device.param_meta.update(record.get("param_meta") or {})
                device.last_seen = record.get("last_seen") or 0.0
            self._bus.discovered = bool(snapshot.get("discovered"))
        except (AttributeError, TypeError, ValueError) as exc:
            LOGGER.debug("Truma %s: ignoring stored bus: %s", self.unique_id, exc)
            return
        LOGGER.debug(
            "Truma %s: restored %d bus devices from the last session",
            self.unique_id,
            len(self._bus.devices),
        )

    def _bus_snapshot(self) -> dict:
        """The part of the bus worth keeping across a restart.

        Only what is JSON-safe: a value the panel sent as a structure that
        does not survive the trip is dropped rather than failing the save.
        """

        def _safe(items: dict) -> dict:
            out = {}
            for key, value in items.items():
                try:
                    json.dumps(value)
                except (TypeError, ValueError):
                    continue
                out[key] = value
            return out

        devices: dict[str, dict] = {}
        for addr, device in self._bus.devices.items():
            if not isinstance(device, Device) or not device.params:
                continue
            devices[f"0x{addr:04X}"] = {
                "params": _safe(device.params),
                "param_meta": _safe(device.param_meta),
                "last_seen": device.last_seen,
            }
        return {"devices": devices, "discovered": self._bus.discovered}

    def _data_to_store(self) -> dict:
        """Everything the store holds, with the bus snapshot brought up to date."""
        self._stored["bus"] = self._bus_snapshot()
        return self._stored

    @callback
    def _schedule_bus_save(self, delay: float = _BUS_SAVE_DELAY) -> None:
        """Write the bus snapshot a little later, coalescing bursts of frames."""
        self._store.async_delay_save(self._data_to_store, delay)

    def _prefer_identity(self) -> bool:
        """Whether to dial the identity address before the RPAs.

        With no memory, keep the old order (RPAs first). With one, follow it --
        unless it just failed, in which case try the other kind next. That
        alternation is what makes a wrong memory cost one attempt rather than
        the connection: a host that loses the route it learned (a kernel
        upgrade taking the local adapter away, a proxy that moved) finds the
        other one by itself instead of looking like broken hardware.
        """
        if self._address_kind is None:
            return False
        prefer = self._address_kind == ADDR_IDENTITY
        return not prefer if self._kind_stale else prefer

    async def _remember_address_kind(self, kind: str) -> None:
        """Persist the kind of address that just carried a session.

        Persisted rather than kept in memory because the cost this avoids is
        paid at startup: the reporter in issue #13 measured 11.5 minutes from
        HA start to a live session, against 1.2 minutes when the working
        address was dialled first.
        """
        self._kind_stale = False
        if kind == self._address_kind:
            return
        LOGGER.debug(
            "Truma %s: connects on the %s address; remembering it",
            self.unique_id,
            kind,
        )
        self._address_kind = kind
        self._stored["address_kind"] = kind
        await self._store.async_save(self._stored)

    async def _run(self) -> None:
        """Maintain the BLE session, reconnecting with exponential backoff."""
        delay = _RECONNECT_DELAY_BASE
        while not self._stop:
            connected = False
            failure: str | None = None
            self._end_reason = None
            try:
                connected = await self._connect_and_run()
            except Exception as exc:  # noqa: BLE001
                failure = str(exc) or type(exc).__name__
                LOGGER.debug("Truma session ended: %s", exc)
                self._end_reason = self._end_reason or str(exc)
                self._note_attempt_failed()
                self._note_failure_in_range()
            finally:
                # Always tear the client down before the next attempt so a
                # half-open link never lingers holding a connection slot (the
                # ghost that otherwise needs a manual power-cycle). By the time
                # we get here a session on a live link has already been
                # restarted in place as often as it is allowed to be (see
                # _finish_startup), so this close is the last resort.
                await self._disconnect_client(self._end_reason)
                self._connected_event.clear()
            self._record_round_end(connected, failure)
            if connected and self.poll_interval and not self._stop:
                # Poll mode: the link going away is the plan, not a fault. The
                # reading we just took is still the current state, so leave the
                # entities alone -- flagging disconnected here made every value
                # flash up and then go "unavailable" until the next poll.
                LOGGER.debug(
                    "Truma %s: poll finished, staying available until the next one",
                    self.unique_id,
                )
            else:
                self._mark_disconnected()
            if self._stop:
                break
            # A session that actually connected resets the backoff (a healthy
            # link that just dropped should return fast); a failed attempt grows
            # it after the wait, so a persistently unreachable panel backs off
            # the shared adapter instead of hammering it.
            if connected or self._session_ok:
                self._failures_in_range = 0
            if connected and self.poll_interval:
                # A completed poll is not a failure to back off from; the next
                # one is simply due later.
                delay = self.poll_interval
            elif connected:
                delay = _RECONNECT_DELAY_BASE
                # A real connection means our address set is healthy; forget any
                # past failures so a later reconnect starts from a clean slate.
                self._avoid.clear()
            LOGGER.debug("Truma %s reconnecting in %ss", self.unique_id, delay)
            await self._wait_before_retry(delay)
            if not connected:
                delay = min(delay * 2, _RECONNECT_DELAY_MAX)

    def _note_failure_in_range(self) -> None:
        """Ask for a re-pair when connects keep failing with the panel in range.

        Counted only for attempts that never got a session up while the panel
        was advertising: a panel that is off or out of range is not a lost
        bond. Asked once per run of failures, at the threshold; Home Assistant
        shows it as a "Reconfigure" card, which runs the same pairing step as
        setup (WomoNET/ha-truma-inetx).
        """
        if self._session_ok or self._async_note_proxy_offline():
            return
        if not async_panel_advertising(self.hass, self.unique_id):
            return
        self._failures_in_range += 1
        if self._failures_in_range == _FAILURES_BEFORE_REPAIR:
            LOGGER.warning(
                "Connecting to %s keeps failing although it is in range; the "
                "panel may have dropped Home Assistant's Bluetooth pairing",
                self.unique_id,
            )
            self.config_entry.async_start_reauth(self.hass)
            self._async_raise_cannot_connect()

    def _note_attempt_failed(self) -> None:
        """Learn from an attempt that ended badly, at both levels.

        The address: if the attempt never got a link up, demote it so the
        resolver rotates to another advertised RPA next round instead of
        hammering a post-pairing phantom (see bt.py). It is a demotion, not a
        ban -- when it is the only route left the resolver still hands it back,
        which is what a transient failure (the panel holding the slot of a
        just-closed session) needs. Only a failed *connect* leaves
        ``_last_addr`` set; a later failure clears it.

        The address KIND: if the kind we remember just failed to carry a
        session, ignore the memory next time and try the other one; if it was
        the other kind that failed, go back to the memory. Alternating is what
        keeps a stale memory from wedging a host whose working route changed --
        a kernel upgrade taking the local adapter away, say. A session that ran
        and then dropped teaches nothing here, so ``_session_ok`` gates it.
        """
        if self._last_addr:
            self._avoid.add(self._last_addr)
        if not self._session_ok and self._last_kind is not None:
            self._kind_stale = self._last_kind == self._address_kind

    async def _wait_before_retry(self, delay: float) -> None:
        """Sleep ``delay`` seconds; wake early on stop, or for a pending write.

        ``_writes_pending`` is the source of truth and ``_wake_event`` only the
        nudge, so a write that lands in the gap between sessions cannot be
        missed by clearing the event at the wrong moment.
        """
        if self._writes_pending:
            return
        self._wake_event.clear()
        if self._writes_pending:  # set while we were clearing
            return
        stop = asyncio.ensure_future(self._stop_event.wait())
        wake = asyncio.ensure_future(self._wake_event.wait())
        try:
            await asyncio.wait(
                {stop, wake}, timeout=delay, return_when=asyncio.FIRST_COMPLETED
            )
        finally:
            stop.cancel()
            wake.cancel()

    async def _connect_and_run(self) -> bool:
        """Connect, run startup, then hold until the link drops.

        Returns ``True`` once the connection was established (so the caller
        resets the backoff). Raises if the connection could not be established.
        """
        assert self._identity is not None
        # Nothing has been dialled or proved yet this round. Clearing the kind
        # matters: an attempt that ends before it picks an address (the panel
        # silent, nothing connectable) is not evidence about address kinds, and
        # last round's kind left lying here would flip the memory on it.
        self._session_ok = False
        self._last_kind = None
        client = TrumaBleClient(self._identity)
        client.on_data(self._on_frame)
        # Track the client before connecting so a failed/partial connect is
        # still torn down by _run's finally (freeing the connection slot).
        self._client = client

        # First attempt after a fresh pairing: adopt the live connection the
        # config flow handed off, instead of reconnecting. This is what avoids
        # the post-pairing RPA wedge — never disconnect the bonded link.
        initial = self._initial_client
        self._initial_client = None  # consume: adopt only once
        if initial is not None:
            if initial.is_connected:
                LOGGER.debug(
                    "Truma %s: adopting handed-off pairing connection %s",
                    self.unique_id,
                    initial.address,
                )
                self._last_addr = None
                # An adopted link was dialled by the config flow, not by us,
                # so it says nothing about which address kind this host
                # connects on.
                self._last_kind = None
                await client.adopt(initial)
                return await self._finish_startup(client)
            # Handed-off link dropped in the setup gap — discard and connect
            # fresh below.
            LOGGER.debug(
                "Truma %s: handed-off connection was already closed; "
                "connecting fresh",
                self.unique_id,
            )
            try:
                await initial.disconnect()
            except Exception as exc:  # noqa: BLE001 - best effort
                LOGGER.debug("Truma %s stale handoff disconnect: %s", self.unique_id, exc)

        ble_device = async_resolve_device(
            self.hass,
            self.unique_id,
            avoid=self._avoid,
            prefer_identity=self._prefer_identity(),
        )
        if ble_device is None and self._avoid:
            # Nothing is on air at all, so the grudges are about addresses the
            # panel no longer uses. Drop them: a set that only ever grew would
            # keep demoting whatever the panel comes back on. (It cannot be
            # "everything was avoided" — avoid only demotes, so a reachable
            # address is always returned; see bt.async_resolve_device.)
            LOGGER.debug(
                "Truma %s: nothing advertising; forgetting past failures",
                self.unique_id,
            )
            self._avoid.clear()
        if ble_device is None:
            # Silence usually means the opposite of unreachable: BlueZ is
            # already holding a link, so the panel has a central and stops
            # advertising. Take BlueZ's own device object and attach to it.
            ble_device = await device_from_bluez(self.unique_id)
            if ble_device is not None:
                LOGGER.debug(
                    "Truma %s: not advertising, but BlueZ has the device; "
                    "attaching to its object",
                    self.unique_id,
                )
        if ble_device is None:
            self._async_note_no_route()
            raise HomeAssistantError(
                f"Truma {self.unique_id} not currently advertising"
            )
        # A resolve that succeeded disproves the issue outright: something
        # connectable reached the panel. (The adopted-handoff path above needs
        # no equivalent -- it only happens straight after pairing, which itself
        # required a working route, so the issue cannot already be raised.)
        self._async_clear_no_route()
        self._last_addr = ble_device.address
        self._last_kind = address_kind(self.unique_id, ble_device.address)
        self.history.remember_address(ble_device.address)
        # Dial while the panel is still audible: the resolved address is only
        # good for as long as the host's cache of it is (see
        # bt.async_wait_until_heard). A stale dial costs a ~20 s timeout during
        # which nothing scans, so it keeps itself stale.
        if not await async_wait_until_heard(self.hass, self.unique_id):
            # Silence is not a reason to give up: the commonest cause of it is
            # that something already holds a link to the panel, and a panel
            # with a central does not advertise. Connecting then costs nothing
            # and attaches to that link instead of leaving it unused, which is
            # exactly the hole a wait-only gate digs. A genuinely absent panel
            # costs one connect timeout.
            LOGGER.debug(
                "Truma %s: connecting without a fresh advert", self.unique_id
            )
        # Frames belong to the link they arrived on; without this a link that
        # drops during startup would be logged with the previous one's age.
        self._last_frame = 0.0
        await client.connect(ble_device, disconnected_callback=self._on_link_dropped)
        # The connection established, so this address is not the phantom —
        # clear the blame marker so a later failure (startup, a mid-session
        # drop) does not wrongly banish a perfectly good address.
        self._last_addr = None

        return await self._finish_startup(client)

    @property
    def address_kind(self) -> str | None:
        """Which kind of address the panel last answered on, if known.

        Exposed for diagnostics: it is the one piece of per-host state this
        integration learns, and a download that does not say which address kind
        a host settled on cannot explain its connect times.
        """
        return self._address_kind

    @property
    def session_transport(self) -> str | None:
        """Which transport carried the last session that came up, if any.

        Exposed for diagnostics beside :attr:`address_kind`: the address kind
        says which address answered, this says which adapter it answered on.
        Neither is dialled on (see ble.TrumaBleClient.transport).
        """
        return self._session_transport

    def device_info(self, addr: int) -> DeviceInfo:
        """The Home Assistant device an entity at a bus address belongs to.

        One HA device per bus address that has published something, hanging
        off the panel. That is what the panel is: a gateway onto a TIN bus of
        Truma appliances, a CI bus of vehicle electrics and third-party air
        conditioners, a CAN bus and Bluetooth gas sensors. Folding all of it
        into a single device -- which is what this did, with the model
        hard-coded to "iNet X (Combi)" -- meant a roof air conditioner's fan
        and a Combi's fan were two entities on one device with nothing saying
        which was which.

        The panel itself is that hub rather than a device below it. It is the
        thing this integration holds a Bluetooth link to, so giving it a
        second HA device beside the config entry's own would list the same
        appliance twice. DEV_PANEL is assumed to be the panel's address, as it
        is everywhere else here; if some installation numbers it differently
        the cost is one extra device, not a broken one.

        Names come from what the bus says: the panel's own name for a device
        under Identify.Name, plus the owner's own label for it where there is
        one -- GasBtl.Name reads "Links" on one bottle and "Rechts" on the
        other, so the two devices are "Truma LevelControl Links" and "Truma
        LevelControl Rechts". That is the one identity that survives a
        re-pairing: the instance is part of the address and is reassigned,
        while the label is stored in the device. Where no label is published,
        or two devices share one, the class instance separates them instead --
        but only where there is something to separate. Two gas-bottle sensors
        publishing "Truma LevelControl" get 0x0603's and 0x0604's instances,
        because "Truma LevelControl" twice would be no better than the flat
        reading that mixed them up; a bus whose names are already distinct
        keeps them as they are. Measured on the bus of #23, where the suffix
        used to fire on every instance above 1: a Schaudt block and a Dometic
        roof unit share device class 0x04 and nothing else, and came up as
        "EBL25x 5" and "FreshJet 6" -- two numbers answering a question the
        names had already answered.

        A device that publishes no name is named by its address rather than by
        a class-to-product mapping that cannot be verified -- those same two
        share a device class. The one exception is _KNOWN_NAMES, and it is an
        exception only for addresses that name nothing themselves.
        """
        if addr == DEV_NOT_DETECTED:
            return self.placeholder_device_info(PLACEHOLDER_OTHER)
        if addr == DEV_PANEL:
            panel = self._bus.devices.get(addr)
            return DeviceInfo(
                identifiers={(DOMAIN, self.unique_id)},
                # The advertised BLE name, not the panel's Identify.Name:
                # two panels in one Home Assistant would otherwise be two
                # devices with the same name.
                name=self.unique_id,
                manufacturer=MANUFACTURER,
                model=(panel.name if panel else None) or MODEL,
                serial_number=panel.serial if panel else None,
                **_versions(panel),
            )
        device = self._bus.device(addr)
        base = device.name or _KNOWN_NAMES.get(addr)
        label = device.label
        if base is None and label is None:
            # Already unique, and already says where it is.
            name = f"Bus device 0x{addr:04X}"
        elif base is None:
            name = label
        elif label and label != base and self._bus.label_is_unique(addr, label):
            name = f"{base} {label}"
        elif self._bus.name_is_unique(addr, base):
            name = base
        else:
            name = f"{base} {device.instance}"
        #
        # ``via_device`` names the hub by its identifiers and is deprecated as
        # of 2026.8 -- it stops working in 2027.8. ``via_device_id`` names it
        # by the registry's own id for it, which is why the panel is
        # registered before any platform is forwarded (see __init__.py): the
        # id does not exist until it is. Both are kept because this runs on
        # whatever Home Assistant the vehicle has, and the older one does not
        # know the new key at all -- it would reject the whole device info and
        # leave the vehicle with no devices rather than with a flat list.
        return _with_hub(
            self,
            identifiers={(DOMAIN, f"{self.unique_id}_{addr:04X}")},
            name=name,
            model=device.name,
            serial_number=device.serial,
            **_versions(device),
        )

    def ha_timers_device_info(self) -> DeviceInfo:
        """The device the Home Assistant timers sit on, below the panel.

        Not a bus device: these timers live in Home Assistant (timers.py), so
        they get a device of their own, "Timers (HA)", rather than sitting on
        the panel beside its own six timer slots -- two kinds of timer on one
        device with nothing saying which was which.
        """
        return _with_hub(
            self,
            identifiers={(DOMAIN, f"{self.unique_id}_ha_timers")},
            name="Timers (HA)",
            manufacturer=MANUFACTURER,
            model="Home Assistant timers",
        )

    def placeholder_identifier(self, group: str) -> str:
        """The device identifier of one placeholder group.

        "other" keeps the identifier the single "Not detected" device had, so
        updating renames that device instead of orphaning it.
        """
        base = f"{self.unique_id}_{DEV_NOT_DETECTED:04X}"
        return base if group == PLACEHOLDER_OTHER else f"{base}_{group}"

    def placeholder_device_info(self, group: str) -> DeviceInfo:
        """The device the stand-ins for one kind of absent hardware sit on.

        Named by the hardware ("Truma Combi") so an owner can
        tell at a glance what each group would need and hide a whole group.
        When the hardware does turn up, its entities are built on the real
        bus device, named by the device itself, and the stand-ins go.
        """
        name, model = PLACEHOLDER_GROUPS[group]
        return _with_hub(
            self,
            identifiers={(DOMAIN, self.placeholder_identifier(group))},
            name=name,
            manufacturer=MANUFACTURER,
            model=model,
        )

    def panel_timers_device_info(self) -> DeviceInfo:
        """The device the panel's own timer slots sit on, below the panel.

        The six slots, their schedules and the armed count are one feature,
        and the panel's device page is long enough without them. A device of
        their own, "Timers (iNet X)", also sits beside "Timers (HA)" so the
        two kinds of timer read as a pair. Entity ids do not move with it:
        Home Assistant keeps an entity's id when its device changes.
        """
        return _with_hub(
            self,
            identifiers={(DOMAIN, f"{self.unique_id}_panel_timers")},
            name="Timers (iNet X)",
            manufacturer=MANUFACTURER,
            model="iNet X panel timers",
        )

    def device_is_named(self, addr: int) -> bool:
        """Whether this address's device name is the one it will keep.

        Home Assistant builds an entity id out of the device's name at the
        moment the entity is created and never revises it, so an entity built
        while a device is still "Bus device 0x0201" carries that placeholder
        for good. Measured on the bus of #23: nine of about seventy entities
        came up as ``climate.bus_device_0x0201``,
        ``sensor.bus_device_0x0405_storungscode`` and so on, while their
        siblings on the same devices came up as ``combi_6_e_*`` and
        ``ebl25x_5_*`` -- a race, not a rule, and one the owner could only fix
        by renaming nine entities by hand.

        The race is in the startup order rather than in the bus: subscribing
        (session.run_startup step 2) makes the panel push values, and the
        parameter descriptions that carry Identify.Name are not asked for
        until step 4. So a heater's room temperature routinely arrives a few
        seconds before the heater's name.

        What the caller waits for is therefore the name, not the value:

        * the panel is named after the config entry and never waits,
        * a device that has published Identify.Name or its own label is named,
        * an address in _KNOWN_NAMES is named without publishing anything,
        * and once discovery has finished, every device that was going to
          name itself has -- so the address placeholder is the final answer
          for the rest (0x0601 publishes BleDeviceManagement and no Identify
          at all) rather than a value still in flight.

        Waiting is safe in a way that not waiting is not: the entities appear
        seconds later, while a wrong entity id is permanent.
        """
        if addr == DEV_PANEL or addr in _KNOWN_NAMES or self._bus.discovered:
            return True
        device = self._bus.devices.get(addr)
        return device is not None and (
            device.name is not None or device.label is not None
        )

    @callback
    def async_sync_device_names(self) -> None:
        """Update registered devices whose identity arrived after they were.

        The gate above closes the window for a device that names itself during
        startup, and this closes it for one that names itself later: a
        battery-powered gas sensor that wakes up minutes in gets its entities
        (and therefore its Home Assistant device) as soon as discovery is
        over, under the address placeholder, and would otherwise keep that
        name until something else caused an entity to be created.

        The same call is what stops a name going backwards. A device is
        registered afresh by every entity built on it, so on the vehicle of
        #23 three named devices fell back to "Bus device 0xNNNN" and lost
        their model with the name -- an entity created early in a session
        re-registered the device under the placeholder, and nothing created
        later put it back.

        ``name_by_user`` is untouched, so a device the owner has renamed keeps
        the owner's name: Home Assistant shows that in preference to ours.

        The versions are kept up to date the same way, the panel's included,
        so a panel update shows without the device being set up again. They
        wait for discovery to finish, because the parts of a version arrive
        one by one and half of one is not a version.
        """
        registry = dr.async_get(self.hass)
        for addr in list(self._bus.devices):
            if not self.device_is_named(addr):
                continue
            # The panel is the hub, registered under the bare unique id.
            identifier = (
                self.unique_id if addr == DEV_PANEL else f"{self.unique_id}_{addr:04X}"
            )
            entry = registry_device(
                registry, (DOMAIN, identifier), self.config_entry.entry_id
            )
            if entry is None:
                continue
            info = device_info_fields(self.device_info(addr))
            wanted = {"name": info.get("name"), "model": info.get("model")}
            if self._bus.discovered:
                wanted |= _versions(self._bus.devices[addr])
            if all(getattr(entry, key) == value for key, value in wanted.items()):
                continue
            registry.async_update_device(entry.id, **wanted)

    @property
    def detected_only(self) -> bool:
        """Whether entities are created only for hardware the bus has shown.

        Fixed for the life of the entry: the entities were built by it, so a
        change to the option is applied by reloading (see __init__.py).
        """
        return self._detected_only

    @property
    def poll_interval(self) -> int:
        """Seconds between polls, or 0 to hold the connection open."""
        return int(
            self.config_entry.options.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL)
        )

    async def _finish_startup(self, client: TrumaBleClient) -> bool:
        """Run startup on a connected client, then hold until the link drops.

        Shared by the fresh-connect and adopted-handoff paths. Returns ``True``
        (the connection is up, so the caller resets the backoff).

        A session that fails while its link is still up is restarted on that
        link (see _IN_LINK_RESTARTS_MAX) before it is handed back to be
        closed: a startup that failed or timed out, a hold that went quiet, a
        send whose acknowledgement went missing. Only a link that is gone, a
        stop, or the restarts running out end the session as before.
        """
        restarts = 0
        while True:
            try:
                await self._run_startup(client)
            except HomeAssistantError as exc:
                if not self._may_restart_in_link(client, restarts):
                    raise
                restarts += 1
                await self._restart_in_link(client, str(exc), restarts)
                continue
            ended = await self._run_session(client)
            if ended is None:
                return True
            reason, held = ended
            if held >= _IN_LINK_HEALTHY:
                # It ran long enough to prove the last restart worked; this is
                # a new failure, not the same one coming back.
                restarts = 0
            if not self._may_restart_in_link(client, restarts):
                self._end_reason = reason
                return True
            restarts += 1
            await self._restart_in_link(client, reason, restarts)

    def _may_restart_in_link(self, client: TrumaBleClient, restarts: int) -> bool:
        """Whether a failed session may be restarted on its own link.

        Not in poll mode, where the link is closed after every reading anyway
        and the next poll is the restart. Not while stopping. And only on a
        link that is actually still up: one that is gone has nothing to
        restart on, and is reconnected as before.
        """
        return (
            not self._stop
            and not self.poll_interval
            and restarts < _IN_LINK_RESTARTS_MAX
            and getattr(client, "link_up", False)
        )

    async def _restart_in_link(
        self, client: TrumaBleClient, reason: str, attempt: int
    ) -> None:
        """Restart the session on the link that is still up.

        Waits out any late reply first (see _IN_LINK_SETTLE), then wipes the
        transport's session state and leaves startup to register and subscribe
        again. Raises if the link went away meanwhile, which hands the session
        back to the loop to be reconnected as before.
        """
        LOGGER.warning(
            "Truma %s: %s -- restarting the session on the link that is still "
            "up (attempt %d of %d) instead of closing it, because a closed link "
            "makes the panel refuse new connections until it is power-cycled",
            self.unique_id,
            reason.removeprefix(f"Truma {self.unique_id}: "),
            attempt,
            _IN_LINK_RESTARTS_MAX,
        )
        self._record(
            SESSION_RESTARTED,
            reason=reason.removeprefix(f"Truma {self.unique_id}: "),
            attempt=attempt,
        )
        self._connected_event.clear()
        # No session, no current values and no way to send a command: say so
        # until the panel has registered us again, as a reconnect does.
        self._mark_disconnected()
        await asyncio.sleep(_IN_LINK_SETTLE)
        if self._stop or not await client.reset_session():
            raise HomeAssistantError(
                f"Truma {self.unique_id}: the link went away while the session "
                "was being restarted on it"
            )
        self._last_frame = self.hass.loop.time()

    async def _run_session(self, client: TrumaBleClient) -> tuple[str, float] | None:
        """Hold an established session until it ends.

        Returns None when it ended the way it is meant to -- a stop, a
        completed poll, or a link that went away -- and ``(reason, seconds
        held)`` when it ended on a link that may still be up, which is the case
        the caller can restart in place.
        """
        # Every device on the bus has now been asked to describe itself, so
        # whatever has not named itself by here is not going to: anything
        # waiting for a device's identity may stop waiting (see
        # device_is_named).
        self._bus.discovered = True
        self._session_ok = True
        self._session_transport = client.transport
        self._record_connected(client)
        if self._last_kind is not None:
            # The panel answered, encrypted and subscribed on this address, so
            # this is the kind that works here. Connecting alone would not have
            # been proof: a path can establish a link and then fail to encrypt.
            await self._remember_address_kind(self._last_kind)

        # In poll mode this stays True between polls: it means "we are in
        # touch with the panel", not "a link is open this instant". The link
        # coming and going every interval is an implementation detail and
        # should not flap the connectivity sensor or blank every entity.
        self._bus.connected = True
        self._bus.assigned_addr = client.assigned_addr
        self.async_set_updated_data(self._bus)
        self.async_sync_device_names()
        LOGGER.info("Truma %s connected and subscribed", self.unique_id)
        # Discovery is complete, so this is the fullest picture of the bus a
        # session will give; keep it for the next start.
        self._schedule_bus_save(0)
        self._connected_event.set()

        # Startup just delivered frames, so seed the watchdog from now.
        self._last_frame = self.hass.loop.time()

        if self.poll_interval:
            # Poll mode: the reading is in hand, so let the link go and free the
            # connection slot. Wait only until the panel stops talking.
            started = self.hass.loop.time()
            while not self._stop and client.connected:
                await asyncio.sleep(1)
                if self._writes_pending:
                    # Someone is mid-write; do not hang up under them.
                    started = self.hass.loop.time()
                    continue
                quiet = self.hass.loop.time() - self._last_frame
                if quiet >= _POLL_QUIET:
                    break
                if self.hass.loop.time() - started >= _POLL_MAX_DWELL:
                    LOGGER.debug(
                        "Truma %s: still talking after %ss; ending the poll anyway",
                        self.unique_id,
                        _POLL_MAX_DWELL,
                    )
                    break
            LOGGER.debug(
                "Truma %s: poll complete, disconnecting for %ss",
                self.unique_id,
                self.poll_interval,
            )
            self._end_reason = "the poll is complete"
            return None

        # Connected mode: hold the link, watching for a data stall and keeping
        # the on-demand sensors measuring.
        held_from = self.hass.loop.time()
        next_measure = held_from + _MEASURE_INTERVAL
        last_probe = self.hass.loop.time()
        while not self._stop and client.connected:
            await asyncio.sleep(1)
            now = self.hass.loop.time()
            if (
                now - self._last_frame >= _KEEPALIVE_AFTER
                and now - last_probe >= _KEEPALIVE_AFTER
            ):
                last_probe = now
                if await session.keep_alive(client):
                    self._last_frame = self.hass.loop.time()
            if now >= next_measure:
                # Schedule from now rather than from the previous slot: a send
                # that blocks on its acknowledgement must not leave a backlog
                # of missed slots to fire back to back.
                next_measure = now + _MEASURE_INTERVAL
                await self._request_measurements(client)
            if self.hass.loop.time() - self._last_frame > _DATA_STALL_TIMEOUT:
                # Said by _restart_in_link, or by the close that follows when
                # the link cannot be restarted on -- not here, where it would
                # promise a reconnect that may not happen.
                return (
                    f"no data for {_DATA_STALL_TIMEOUT}s",
                    self.hass.loop.time() - held_from,
                )
        if self._stop:
            return None
        if getattr(client, "link_up", False):
            # The link is there and the session is not: a send went
            # unacknowledged and the transport gave the session up (see
            # TrumaBleClient._send_locked).
            return (
                "a send went unacknowledged and the transport gave the session up",
                self.hass.loop.time() - held_from,
            )
        self._end_reason = self._end_reason or "the link went away"
        return None

    async def _run_startup(self, client: TrumaBleClient) -> None:
        """Run the session's startup sequence on a connected client.

        The sequence itself lives in ``session.py``, which imports no Home
        Assistant, so that it can also be driven from a terminal against real
        hardware (``tools/dump_bus.py --live``).
        What is left here is the translation into Home Assistant's own
        exception, so that the session loop keeps seeing one kind of failure.
        """
        try:
            await asyncio.wait_for(
                session.run_startup(
                    client,
                    self._bus,
                    self._identity,
                    self.unique_id,
                    self.hass.loop.time,
                ),
                _STARTUP_TIMEOUT,
            )
        except TimeoutError as exc:
            message = (
                f"Truma {self.unique_id}: startup did not finish within "
                f"{_STARTUP_TIMEOUT}s; the session is being dropped and retried"
            )
            LOGGER.warning(message)
            raise HomeAssistantError(message) from exc
        except session.StartupFailed as exc:
            raise HomeAssistantError(str(exc)) from exc

    async def _request_measurements(self, client: TrumaBleClient) -> None:
        """Ask the on-demand sensors for a fresh reading; see session.py."""
        await session.request_measurements(client, self._bus, self.unique_id)

    @callback
    def _on_frame(self, parsed: dict) -> None:
        """Handle a decoded V3 frame and update state.

        The decoding itself is in ``session.handle_frame``, which imports no
        Home Assistant, so the same frames can be filed into a bus from a
        terminal. What is left here is the two things only Home Assistant
        cares about: the stall watchdog, and telling the entities.
        """
        # Any frame proves the link is alive; feed the stall watchdog.
        self._last_frame = self.hass.loop.time()

        if session.handle_frame(self._bus, parsed, self._client, self.unique_id):
            self.async_set_updated_data(self._bus)
            self._schedule_bus_save()
            # A frame can carry the Identify.Name of a device that is already
            # registered, which is the one thing the entity-creation gate
            # cannot cover.
            self.async_sync_device_names()

    @callback
    def _mark_disconnected(self) -> None:
        """Flag the link as down and notify entities."""
        if self._bus.connected:
            self._bus.connected = False
            self.async_set_updated_data(self._bus)

    async def _client_for_write(self) -> TrumaBleClient:
        """A connected client to write through, waking a poll if need be.

        In connected mode there is always a live link. In poll mode there
        usually is not: hanging up between readings is the point. Rather than
        refuse the command -- which is what a button press got, "Truma panel is
        not connected" -- ask the loop for a session now and wait for it. The
        poll will not hang up while the write is outstanding.
        """
        client = self._client
        if (
            client is not None
            and client.connected
            # Not while a session is being restarted on its link: until the
            # panel has registered us again, a write would go out from the
            # default address, which the panel does not route.
            and getattr(client, "registered", True)
        ):
            return client
        if not self.poll_interval:
            raise HomeAssistantError("Truma panel is not connected")

        LOGGER.debug("Truma %s: write requested; waking a poll", self.unique_id)
        self._wake_event.set()
        try:
            await asyncio.wait_for(
                self._connected_event.wait(), timeout=_WRITE_CONNECT_TIMEOUT
            )
        except TimeoutError:
            raise HomeAssistantError(
                "Truma panel did not answer in time for the command"
            ) from None
        client = self._client
        if client is None or not client.connected:
            raise HomeAssistantError("Truma panel is not connected")
        return client

    @property
    def writes_unconfirmed(self) -> int:
        """How many writes the panel had not published by the time we looked."""
        return self._writes_unconfirmed

    async def async_write(
        self, addr: int, topic: str, param: str, value: int
    ) -> None:
        """Validate and send a parameter write to the device that owns it.

        ``addr`` is the bus address of the entity's own device, which is where
        the write goes -- the sole exception being the handful of topics the
        panel relays for the bus (see ``COMMAND_DEST``). Addressing a write to
        a device named in the source used to be the bug class of #10: a write
        of AirCooling.TgtTemp to the Combi was acknowledged by the transport
        and then silently dropped, because on that vehicle the thing that
        cools is a roof unit at its own address.

        The device confirms by pushing an updated value, which flows back
        through the normal notification path and updates the entity.
        """
        ok, msg = self._bus.validate_write(addr, topic, param, value)
        if not ok:
            raise HomeAssistantError(f"Invalid Truma command: {msg}")

        # Held across the whole write, not just the wait for a link: in poll
        # mode the loop checks this before hanging up, and releasing it early
        # would let it disconnect between getting the client and sending.
        self._writes_pending += 1
        try:
            client = await self._client_for_write()

            dest = self._bus.command_dest(addr, topic)
            frame = build_write_frame(client.assigned_addr, dest, topic, param, value)
            LOGGER.debug(
                "Truma write %s.%s = %s -> 0x%04X", topic, param, value, dest
            )
            if not await client.send(frame):
                raise HomeAssistantError(
                    f"Truma did not acknowledge write {topic}.{param}={value}"
                )

            if not await self._write_landed(addr, topic, param, value):
                # Held, not lost. Measured by the original project on 2026-11-29:
                # every such write was applied later, after 9.4 s to ~13 min,
                # on a session that was healthy throughout. Raising here turned
                # those into false failures and cost a reconnect each time.
                current = self._bus.device(addr).get(topic, param)
                if current is None:
                    current = self._bus.device(dest).get(topic, param)
                self._writes_unconfirmed += 1
                LOGGER.warning(
                    "Truma: %s.%s=%s is not published yet (it still reads %s "
                    "after %.0fs). The panel is holding the write and has been "
                    "measured to apply such writes seconds to ~13 min later, "
                    "so the value should follow",
                    topic, param, value, current, _WRITE_CONFIRM_TIMEOUT,
                )
        finally:
            self._writes_pending -= 1

    async def _write_landed(
        self, addr: int, topic: str, param: str, value: int
    ) -> bool:
        """Whether the device that owns the parameter published the new value.

        Taken as sent without waiting: a parameter nothing publishes, a
        request flag (``...Req``, e.g. ``ErrorReset.Req``) -- a one-shot
        command whose effect is read elsewhere and which a device may publish
        back as 0 -- and a value that already is the published one.
        """
        if param.endswith("Req"):
            return True
        accepted = _landed_values(topic, param, value)
        # A topic the panel relays (RoomClimate, the climate mode) is published
        # by the panel, not by the heater the entity sits on. Looking only at
        # the heater found nothing and took every such write as applied.
        if self._bus.device(addr).get(topic, param) is None:
            addr = self._bus.command_dest(addr, topic)
        current = self._bus.device(addr).get(topic, param)
        if current is None or current in accepted:
            return True

        loop = asyncio.get_running_loop()
        deadline = loop.time() + _WRITE_CONFIRM_TIMEOUT
        while loop.time() < deadline:
            await asyncio.sleep(0.1)
            if self._bus.device(addr).get(topic, param) in accepted:
                return True
        return False

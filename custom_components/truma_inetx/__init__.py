"""The Truma iNet X (BLE) integration."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components import bluetooth
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import CONF_ADDRESS, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later
from homeassistant.loader import async_get_integration

from .const import (
    CLOSE_ON_UNLOAD,
    CONF_DETECTED_ONLY,
    DEFAULT_DETECTED_ONLY,
    DOMAIN,
    LOGGER,
    PLACEHOLDER_GROUPS,
    cannot_connect_issue_id,
    proxy_offline_issue_id,
)
from .coordinator import (
    TrumaConfigEntry,
    TrumaCoordinator,
    device_info_fields,
    registry_device,
)
from .history import async_remove as async_remove_history
from .offline_alert import OfflineAlert
from .panel_timeline import PanelTimeline
from .panel_timeline import async_remove as async_remove_timeline
from .profiles import rows_for
from .requirements import RequirementsWatch
from .requirements import async_remove as async_remove_requirements
from .tank_alert import TankAlert
from .tank_alert import async_remove as async_remove_tank_alert
from .timers import TimerManager, async_register_services, async_register_websocket
from .truma.const import DEV_PANEL

# Coordinators whose session outlives an unload, waiting to be set up again.
_PARKED = "parked"
# A reload follows within moments; this only has to be longer than a slow one.
_PARK_SECONDS = 60

PLATFORMS: list[Platform] = [
    Platform.CLIMATE,
    Platform.SENSOR,
    Platform.SELECT,
    Platform.SWITCH,
    Platform.NUMBER,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
]

CARD_FILENAME = "truma-climate-dial-card.js"
CARD_URL = f"/{DOMAIN}/{CARD_FILENAME}"
CUSTOM_CARD_FILENAME = "truma-climate-dial-custom-card.js"
CUSTOM_CARD_URL = f"/{DOMAIN}/{CUSTOM_CARD_FILENAME}"
TIMERS_CARD_FILENAME = "truma-timers-card.js"
TIMERS_CARD_URL = f"/{DOMAIN}/{TIMERS_CARD_FILENAME}"
_CARD_REGISTERED = f"{DOMAIN}_card_registered"


async def _async_register_card(hass: HomeAssistant) -> None:
    """Serve the dashboard card and tell the frontend to load it.

    A HACS repository belongs to exactly one category, so this integration
    cannot also be published as a HACS "plugin". Serving the card ourselves
    means it ships and updates with the integration instead of needing a second
    repository to version and tag.

    The integration version is in the query string on purpose: the frontend
    service worker caches these assets for weeks and a browser hard-refresh
    does not bypass it, so without a changing URL an updated card would not
    reach anyone.

    add_extra_js_url puts the card in a race with the frontend bundle: both are
    plain import() calls side by side in index.html, and the bundle is what
    installs the scoped-custom-element-registry polyfill. A card served this way
    must therefore defer its customElements.define() until the frontend exists,
    or it registers in the registry Lovelace has stopped looking at. The card
    file does that and explains it at length -- do not drop that wrapper.
    """
    if hass.data.get(_CARD_REGISTERED):
        return
    hass.data[_CARD_REGISTERED] = True

    await hass.http.async_register_static_paths(
        [
            StaticPathConfig(
                CARD_URL,
                str(Path(__file__).parent / "frontend" / CARD_FILENAME),
                True,
            ),
            StaticPathConfig(
                CUSTOM_CARD_URL,
                str(Path(__file__).parent / "frontend" / CUSTOM_CARD_FILENAME),
                True,
            ),
            StaticPathConfig(
                TIMERS_CARD_URL,
                str(Path(__file__).parent / "frontend" / TIMERS_CARD_FILENAME),
                True,
            ),
        ]
    )

    integration = await async_get_integration(hass, DOMAIN)
    card_mtime = int((Path(__file__).parent / "frontend" / CARD_FILENAME).stat().st_mtime)
    add_extra_js_url(hass, f"{CARD_URL}?v={integration.version}-{card_mtime}")
    custom_mtime = int((Path(__file__).parent / "frontend" / CUSTOM_CARD_FILENAME).stat().st_mtime)
    add_extra_js_url(hass, f"{CUSTOM_CARD_URL}?v={integration.version}-{custom_mtime}")
    timers_mtime = int((Path(__file__).parent / "frontend" / TIMERS_CARD_FILENAME).stat().st_mtime)
    add_extra_js_url(hass, f"{TIMERS_CARD_URL}?v={integration.version}-{timers_mtime}")


async def async_setup_entry(hass: HomeAssistant, entry: TrumaConfigEntry) -> bool:
    """Set up Truma iNet X from a config entry."""
    await _async_register_card(hass)

    address: str = entry.data[CONF_ADDRESS].upper()

    # Not fatal: if the panel is not advertising right now the entities still
    # register (as unavailable) and the session task retries.
    if bluetooth.async_ble_device_from_address(hass, address, True) is None:
        LOGGER.warning(
            "Truma panel %s not currently reachable over BLE; entities will be "
            "unavailable until it is in range",
            address,
        )

    # A just-completed pairing hands off its live, encrypted connection here so
    # the session adopts it instead of reconnecting (which wedges the RPA).
    initial_client = hass.data.get(DOMAIN, {}).get("pending_clients", {}).pop(
        address, None
    )

    coordinator = _async_unpark(hass, entry)
    if coordinator is not None and initial_client is not None:
        # Paired afresh in between: that link is the one to use.
        await coordinator.async_stop()
        coordinator = None
    if coordinator is not None:
        LOGGER.debug("Truma %s: reloaded, still connected", coordinator.unique_id)
        coordinator.async_resume()
    else:
        coordinator = TrumaCoordinator(
            hass, entry, address, initial_client=initial_client
        )
        await coordinator.async_config_entry_first_refresh()
        await coordinator.async_start()
    entry.runtime_data = coordinator

    # Everything past this point runs with a live session behind it, and Home
    # Assistant does not call async_unload_entry for an entry whose setup
    # raised -- so a failure here would leave the session running, holding one
    # of the panel's ~4 connection slots, referenced by nothing. Stop it on the
    # way out and let the failure through unchanged.
    try:
        await _async_finish_setup(hass, entry, coordinator, address)
    except Exception:
        await coordinator.async_stop()
        raise
    return True


@callback
def _async_park(
    hass: HomeAssistant, entry: TrumaConfigEntry, coordinator: TrumaCoordinator
) -> bool:
    """Leave the session running for the setup that follows, if one will.

    Home Assistant applies a changed setting, or an entity switched on, by
    unloading the entry and setting it up again. Closing the link for that cost
    a reconnect each time, and a panel that refuses the reconnect (some do,
    until they are power-cycled) turned a changed setting into an outage. So
    the coordinator is set aside with its session untouched and the next setup
    takes it up again.

    Not when the link should close: the entry was switched off, it is about to
    be paired again, Home Assistant is stopping, or there is no working link to
    keep -- then a reload is somebody's way of asking for a fresh start. If no
    setup comes, the session is stopped after ``_PARK_SECONDS``.
    """
    data = hass.data.setdefault(DOMAIN, {})
    close = data.setdefault(CLOSE_ON_UNLOAD, set())
    if entry.entry_id in close:
        close.discard(entry.entry_id)
        return False
    if entry.disabled_by or hass.is_stopping or not coordinator.data.connected:
        return False

    async def _expire(_event: object) -> None:
        if (left := _async_unpark(hass, entry)) is not None:
            LOGGER.debug("Truma %s: not set up again, stopping", left.unique_id)
            await left.async_stop()

    unsubs = [
        async_call_later(hass, _PARK_SECONDS, _expire),
        hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, _expire),
    ]
    data.setdefault(_PARKED, {})[entry.entry_id] = (coordinator, unsubs)
    return True


@callback
def _async_unpark(
    hass: HomeAssistant, entry: TrumaConfigEntry
) -> TrumaCoordinator | None:
    """The coordinator set aside for this entry, which is then ours to stop."""
    parked = hass.data.get(DOMAIN, {}).get(_PARKED, {}).pop(entry.entry_id, None)
    if parked is None:
        return None
    coordinator, unsubs = parked
    for unsub in unsubs:
        unsub()
    return coordinator


async def _async_finish_setup(
    hass: HomeAssistant,
    entry: TrumaConfigEntry,
    coordinator: TrumaCoordinator,
    address: str,
) -> None:
    """Register the hub, arm the shutdown hook and forward the platforms."""
    # Register the panel up front rather than letting the first entity create
    # it. The panel is the hub every other bus device hangs off, and a
    # via_device pointing at a device that does not exist yet is dropped
    # silently -- so a gas sensor that answers before the panel does would end
    # up at the top level, permanently. It also means a bus that has not
    # spoken yet is still visible as a device, which is the difference between
    # "nothing has answered" and "the integration did nothing".
    hub = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        # Unpacked through a plain dict: unpacking a dataclass DeviceInfo
        # is deprecated from 2026.12 and stops working in 2027.12.
        **device_info_fields(coordinator.device_info(DEV_PANEL)),
    )
    # And hand back the registry's own id for it, which is what a bus device
    # hangs off on a Home Assistant new enough to want one. It is knowable
    # only here, after the panel is registered and before any platform is
    # forwarded, which is exactly the window this call sits in.
    coordinator.hub_device_id = hub.id

    async def _async_stop(_event: Event) -> None:
        """Close the BLE link before Home Assistant exits."""
        # Logged so a later wedge can be told apart at a glance: this line
        # present means we closed the link and the panel should have freed its
        # slot; absent means the link was dropped by the process exiting.
        LOGGER.debug("Truma %s: Home Assistant stopping, closing the BLE link", address)
        await coordinator.async_stop()

    # Home Assistant does NOT unload config entries when it shuts down — on
    # EVENT_HOMEASSISTANT_STOP it only calls ConfigEntry.async_shutdown(), so
    # async_unload_entry below runs on reload/removal but never on a restart.
    # Without this listener the process exits with the BLE link still open: the
    # panel never sees a disconnect, waits out its supervision timeout, and can
    # keep the session (and one of its ~4 connection slots) allocated. It then
    # answers the next connect with ESP_GATT_CONN_FAIL_ESTABLISH until it is
    # power-cycled. Disconnecting while HA is still alive sends a proper
    # link-layer terminate instead, so the panel frees the slot immediately.
    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_stop)
    )

    # Before the platforms, so that a Home Assistant too old to load them still
    # gets the repair that says so.
    coordinator.requirements = RequirementsWatch(
        hass, entry.entry_id, lambda: coordinator.data.connected
    )
    entry.async_on_unload(coordinator.requirements.async_stop)
    await coordinator.requirements.async_start()

    coordinator.timeline = PanelTimeline(hass, entry.entry_id, coordinator)
    entry.async_on_unload(coordinator.timeline.async_stop)
    await coordinator.timeline.async_start()

    alert = OfflineAlert(hass, entry, coordinator)
    alert.async_start()
    entry.async_on_unload(alert.async_stop)

    tanks = TankAlert(hass, entry, coordinator)
    await tanks.async_start()
    entry.async_on_unload(tanks.async_stop)

    if coordinator.detected_only:
        _async_remove_placeholders(hass, entry, coordinator)
    # The "detected hardware only" option decides which entities exist, so a
    # change to it takes a reload to apply.
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    # Home Assistant timers: loaded and armed before the switch platform asks
    # for their switches. Nothing is sent at load -- see timer_logic.py.
    coordinator.timers = TimerManager(hass, entry.entry_id, coordinator)
    await coordinator.timers.async_start()
    entry.async_on_unload(coordinator.timers.async_stop)
    async_register_websocket(hass)
    async_register_services(hass)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def _async_options_updated(hass: HomeAssistant, entry: TrumaConfigEntry) -> None:
    """Reload when an option changes which entities should exist."""
    coordinator = entry.runtime_data
    detected_only = bool(entry.options.get(CONF_DETECTED_ONLY, DEFAULT_DETECTED_ONLY))
    if coordinator.detected_only == detected_only:
        return
    if detected_only:
        # Switching back: the slots the panel calls empty were built only
        # because the option was off, and the reload will not build them
        # again -- so they would linger as "no longer provided". Asked of the
        # live bus now, before the reload, while it still says which are empty.
        _async_remove_unavailable_slots(hass, entry, coordinator)
    hass.config_entries.async_schedule_reload(entry.entry_id)


def _async_remove_unavailable_slots(
    hass: HomeAssistant, entry: TrumaConfigEntry, coordinator: TrumaCoordinator
) -> None:
    """Remove entities for rows that wait for ``avail`` and are still withheld."""
    entities = er.async_get(hass)
    prefix = f"{coordinator.unique_id}_"
    for item in er.async_entries_for_config_entry(entities, entry.entry_id):
        rest = item.unique_id.removeprefix(prefix)
        addr_hex, _, key = rest.partition("_")
        key, _, platform = key.rpartition("_")
        topic, _, param = key.partition(".")
        try:
            addr = int(addr_hex, 16)
        except ValueError:
            continue
        device = coordinator.data.devices.get(addr)
        if device is None or device.meta(topic, param).get("avail") != 0:
            continue
        if any(row.requires_avail for row in rows_for(topic, param, platform)):
            entities.async_remove(item.entity_id)


def _async_remove_placeholders(
    hass: HomeAssistant, entry: TrumaConfigEntry, coordinator: TrumaCoordinator
) -> None:
    """Drop the placeholder devices and their entities once the option is on."""
    devices = dr.async_get(hass)
    entities = er.async_get(hass)
    for group in PLACEHOLDER_GROUPS:
        device = registry_device(
            devices,
            (DOMAIN, coordinator.placeholder_identifier(group)),
            entry.entry_id,
        )
        if device is None:
            continue
        for item in er.async_entries_for_device(
            entities, device.id, include_disabled_entities=True
        ):
            entities.async_remove(item.entity_id)
        devices.async_remove_device(device.id)


async def async_unload_entry(hass: HomeAssistant, entry: TrumaConfigEntry) -> bool:
    """Unload a config entry, and stop its session unless a reload can keep it.

    See ``_async_park`` for the reload.

    The session is stopped even when a platform refuses to unload. A refusal
    already costs the user the reload -- Home Assistant does not set the entry
    up again after a failed unload -- and leaving a live BLE session attached
    to an entry nobody is reading makes it worse: it holds one of the panel's
    ~4 connection slots, so the entry that does not come back cannot be
    reloaded by hand either until Home Assistant is restarted.
    """
    coordinator = entry.runtime_data
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not (unload_ok and _async_park(hass, entry, coordinator)):
        await coordinator.async_stop()
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: TrumaConfigEntry) -> None:
    """Drop this panel's "cannot connect" repair with the panel itself.

    The issue is per panel and cleared by the next good connect, which a
    removed panel never makes.
    """
    from homeassistant.helpers import issue_registry as ir

    if (parked := _async_unpark(hass, entry)) is not None:
        await parked.async_stop()
    await async_remove_requirements(hass, entry.entry_id)
    await async_remove_timeline(hass, entry.entry_id)
    await async_remove_history(hass, entry.entry_id)
    await async_remove_tank_alert(hass, entry.entry_id)

    # The coordinator's own id for the panel (see TrumaCoordinator.unique_id).
    panel = entry.unique_id or entry.data.get(CONF_ADDRESS)
    if panel:
        ir.async_delete_issue(hass, DOMAIN, cannot_connect_issue_id(panel))
        ir.async_delete_issue(hass, DOMAIN, proxy_offline_issue_id(panel))

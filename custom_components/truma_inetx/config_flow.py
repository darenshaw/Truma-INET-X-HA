"""Config flow for the Truma iNet X (BLE) integration.

Discovers the panel over Bluetooth, then walks the user through the one-time
Just Works bond (the panel shows no passkey). The panel uses a rotating
(resolvable private) BLE address, so the unique_id is keyed on the stable
advertised name and the address is treated as a mutable connection detail.
"""

from __future__ import annotations

from functools import partial
from typing import Any

import voluptuous as vol

from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_ble_device_from_address,
    async_discovered_service_info,
)
from collections.abc import Mapping

from homeassistant.config_entries import (
    SOURCE_BLUETOOTH,
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_ADDRESS, CONF_NAME

from .bt import (
    advert_name,
    any_panel_named,
    async_known_name,
    async_resolve_device,
    async_sweep_for_names,
    async_sweep_for_names_soon,
    is_panel_advert,
)
from .const import (
    CLOSE_ON_UNLOAD,
    CONF_DETECTED_ONLY,
    DEFAULT_DETECTED_ONLY,
    DOMAIN,
    LOGGER,
)
from .coordinator import CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL
from .offline_alert import (
    CONF_ALERT_AFTER,
    CONF_ALERT_PHONES,
    DEFAULT_ALERT_AFTER,
    async_phones,
)
from .pairing import ensure_bonded
from .requirements import INSTALL_STEPS, async_install_check
from .slots import all_full, async_slot_uses
from .tank_alert import (
    CONF_FRESH_BELOW,
    CONF_GREY_ABOVE,
    CONF_TANK_PHONES,
    DEFAULT_FRESH_BELOW,
    DEFAULT_GREY_ABOVE,
    FRESH,
    GREY,
    tanks_on,
)

# How long the pairing step busy-loops Pair() while the panel is in add-device
# mode before reporting failure.
_PAIR_TIMEOUT = 60.0

# The pairing step's consent to clear the bond Bluetooth proxies hold.
CONF_FORGET_BOND = "forget_bond"


class TrumaOptionsFlow(OptionsFlow):
    """How often to talk to the panel, which entities to create, who to alert."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the poll interval."""
        if user_input is not None:
            # Merged, so that fields not shown (see below) keep their values.
            return self.async_create_entry(
                data={**self.config_entry.options, **user_input}
            )

        current = self.config_entry.options.get(
            CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL
        )
        detected_only = self.config_entry.options.get(
            CONF_DETECTED_ONLY, DEFAULT_DETECTED_ONLY
        )
        fields: dict[Any, Any] = {
            vol.Required(CONF_POLL_INTERVAL, default=current): vol.All(
                vol.Coerce(int), vol.Range(min=0, max=86400)
            ),
            vol.Required(CONF_DETECTED_ONLY, default=detected_only): bool,
        }
        chosen = list(self.config_entry.options.get(CONF_ALERT_PHONES) or ())
        for_tanks = list(self.config_entry.options.get(CONF_TANK_PHONES) or ())
        phones = async_phones(self.hass)
        # A chosen phone that is gone just now stays listed, or saving would
        # refuse it as a value the form does not offer.
        phones |= {
            phone: phone for phone in (*chosen, *for_tanks) if phone not in phones
        }
        if phones:
            from homeassistant.helpers import config_validation as cv

            after = self.config_entry.options.get(CONF_ALERT_AFTER, DEFAULT_ALERT_AFTER)
            fields[vol.Optional(CONF_ALERT_PHONES, default=chosen)] = cv.multi_select(
                phones
            )
            fields[vol.Required(CONF_ALERT_AFTER, default=after)] = vol.All(
                vol.Coerce(int), vol.Range(min=2, max=1440)
            )
            # Asked only about tanks this vehicle has reported. An entry that is
            # not set up has no coordinator to ask.
            bus = getattr(
                getattr(self.config_entry, "runtime_data", None), "data", None
            )
            # The ranges leave room past the level for the alert to re-arm.
            levels = [
                (conf, default, limits)
                for topic, conf, default, limits in (
                    (FRESH, CONF_FRESH_BELOW, DEFAULT_FRESH_BELOW, (0, 95)),
                    (GREY, CONF_GREY_ABOVE, DEFAULT_GREY_ABOVE, (5, 100)),
                )
                if tanks_on(bus, topic)
            ]
            if levels:
                fields[vol.Optional(CONF_TANK_PHONES, default=for_tanks)] = (
                    cv.multi_select(phones)
                )
            for conf, default, (low, high) in levels:
                level = self.config_entry.options.get(conf, default)
                fields[vol.Required(conf, default=level)] = vol.All(
                    vol.Coerce(int), vol.Range(min=low, max=high)
                )
        return self.async_show_form(step_id="init", data_schema=vol.Schema(fields))


class TrumaConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Truma iNet X."""

    @staticmethod
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Expose the poll-interval option."""
        return TrumaOptionsFlow()

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._discovery_info: BluetoothServiceInfoBleak | None = None
        # keyed by stable device name -> latest advertisement seen
        self._discovered: dict[str, BluetoothServiceInfoBleak] = {}
        # The panel being added, resolved before the pairing step.
        self._name: str | None = None
        self._address: str | None = None
        self._pairing_failed = False
        # Warnings still to show before the pairing step; None until checked.
        self._warnings: list[str] | None = None
        self._warning_names: dict[str, str] = {}

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a Truma panel found by the Bluetooth integration.

        The panel uses a rotating (resolvable private) BLE address, so we key
        the unique_id on the stable advertised name and treat the address as a
        mutable connection detail. This collapses the per-address discovery
        flows into one and keeps the stored address fresh on rediscovery.
        """
        # A service-UUID matcher also routes here, so an advertisement can
        # arrive before HA has resolved the panel's name — leaving only the
        # ephemeral (rotating) address. Skip those so we surface a single,
        # correctly-named discovery instead of a second card titled with the
        # raw MAC. A name-carrying advertisement follows shortly and keys the
        # flow properly.
        #
        # "Follows shortly" is not free: the name rides the scan response, and
        # nothing solicits one on a scanner that is not actively scanning. So
        # ask for a window on the way out, rate-limited, rather than aborting
        # here several times a second forever — see bt.async_sweep_for_names.
        #
        # What is deliberately NOT required is that the name start with the
        # original panel's prefix. That test turned a renamed panel — the iNet X
        # Panel 2 of issue #6 — into a silent abort: the service-UUID matcher
        # routes its advert here, this step drops it, and no discovery card is
        # ever shown. From the outside that is indistinguishable from the
        # integration not hearing the panel at all. Reaching us at all means a
        # Truma-proprietary service UUID matched, which is identification
        # enough; the name is only wanted as a key.
        name = advert_name(discovery_info) or await async_known_name(
            discovery_info.address
        )
        if name is None:
            async_sweep_for_names_soon(self.hass)
            return self.async_abort(reason="awaiting_name")
        # The panel's address rotates, and each new one arrives as a new flow
        # under the same name. Raising here would abort the only flow that has
        # an address still on air, leaving a card that points at a dead one.
        await self.async_set_unique_id(name, raise_on_progress=False)
        # The RPA rotates roughly every 15 minutes and every rotation lands
        # here with a new address. `reload_on_update` defaults to True, which
        # reloaded the whole config entry on each one -- tearing down and
        # rebuilding every platform four times an hour, measured at 85-93 %
        # availability instead of ~99 %. The address is still stored: the
        # update is applied before `reload_on_update` is tested. Nothing needs
        # the reload, because the coordinator resolves the panel's live RPA on
        # every connection via bt.async_resolve_device(), matching on the
        # stable name; entry.data[CONF_ADDRESS] is only a bootstrap hint.
        self._abort_if_unique_id_configured(
            updates={CONF_ADDRESS: discovery_info.address},
            reload_on_update=False,
        )
        if reason := self._async_retire_older_cards(name, discovery_info.address):
            return self.async_abort(reason=reason)
        self._discovery_info = discovery_info
        # The name the flow was keyed on, not the one the advertisement
        # carried: those differ whenever the advert had none and BlueZ
        # supplied it, and everything downstream -- the entry title, the
        # stored CONF_NAME, and the resolver that matches adverts against it
        # -- needs the key rather than the address that stood in for it.
        self._name = name
        self.context["title_placeholders"] = {"name": name}
        return await self.async_step_confirm()

    def _async_retire_older_cards(self, name: str, address: str) -> str | None:
        """Abort an older discovery card for this panel; ``None`` means carry on.

        The newest advertisement owns the card because it is the only one that
        can be dialled (see :meth:`async_step_bluetooth`). Two kinds of flow are
        never retired, and in both cases this flow withdraws instead:

        * a card the user has pressed Submit on -- Home Assistant marks it
          ``dismiss_protected`` precisely so discovery cannot pull the device
          away mid-pairing, and the panel goes quiet during arming anyway;
        * a manual "Add integration" flow, which is a user in the middle of
          choosing. Taking that panel away would be worse than one rotation of
          waiting.
        """
        for flow in self._async_in_progress(
            include_uninitialized=True, match_context={"unique_id": name}
        ):
            context = flow["context"]
            if (
                context.get("source") != SOURCE_BLUETOOTH
                or context.get("dismiss_protected")
                # Older Home Assistant does not set that flag. Being on the
                # pairing step says the same: the user has submitted the card.
                or flow.get("step_id") in ("pair", *INSTALL_STEPS)
            ):
                return "card_in_progress"
            LOGGER.debug(
                "Truma %s: the card at %s is stale, replaced by the one at %s",
                name,
                getattr(flow.get("init_data"), "address", "?"),
                address,
            )
            self.hass.config_entries.flow.async_abort(flow["flow_id"])
        return None

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm adding a discovered panel, then pair."""
        assert self._discovery_info is not None
        assert self._name is not None
        if user_input is not None:
            self._address = self._discovery_info.address
            # The card can outlive the address it was created with.
            self._refresh_address()
            return await self._async_warn_then_pair()
        self._set_confirm_only()
        return self.async_show_form(
            step_id="confirm",
            description_placeholders={"name": self._name},
        )

    async def _async_warn_then_pair(self) -> ConfigFlowResult:
        """Show each requirement that is not met, then pair whatever it was.

        Only when a panel is being added. A re-pair skips it: that panel has
        the same warnings as repairs already.
        """
        if self._warnings is None:
            self._warnings, self._warning_names = async_install_check(self.hass)
        elif not self._warnings:
            # Reading them took time, and the address rotates.
            self._refresh_address()
        if not self._warnings:
            return await self.async_step_pair()
        return self.async_show_form(
            step_id=self._warnings.pop(0),
            data_schema=vol.Schema({}),
            description_placeholders=self._warning_names,
        )

    async def async_step_old_home_assistant(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Home Assistant is older than the integration needs."""
        return await self._async_warn_then_pair()

    async def async_step_old_proxy(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """A Bluetooth proxy runs an ESPHome version with known faults."""
        return await self._async_warn_then_pair()

    async def async_step_dongle_kernel(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """A dongle, no proxy, and a kernel that can't reconnect through one."""
        return await self._async_warn_then_pair()

    async def async_step_listen_only(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Nothing Home Assistant listens with can make a connection."""
        return await self._async_warn_then_pair()

    def _refresh_address(self) -> None:
        """Dial the address the panel is advertising now, not the card's.

        Only the *pairing loop* re-resolves by name on every pass of its
        rotation (``pairing.ensure_bonded``); what this fixes is the one place
        that dials blind -- the pre-dial BlueZ bond, ``_ensure_bonded_bluez(name,
        address, ...)``, and the key the live link is handed to the coordinator
        under. Both took the address captured when the card was created.

        Replacing that address unconditionally would be wrong in the other
        direction: after a bond the panel advertises a *phantom* RPA beside the
        live one, and "freshest" prefers the phantom (pairing.py's rotation
        exists for exactly that). So the rule is narrow -- if the card's address
        is still being advertised, keep it; only when it has gone silent and
        something else with this name is on air does the newer one win. Silence
        with nothing to replace it means keep: the pairing loop will wait for an
        address rather than dial a guess.
        """
        if self._name is None:
            return
        heard = [
            info
            for info in async_discovered_service_info(self.hass)
            if is_panel_advert(info)
            and (advert_name(info) or "").upper() == self._name.upper()
        ]
        if not heard:
            return
        if (self._address or "").upper() in {info.address.upper() for info in heard}:
            return
        newest = max(heard, key=lambda info: getattr(info, "time", 0.0))
        LOGGER.debug(
            "Truma %s: the address rotated while the card was open (%s -> %s)",
            self._name,
            self._address,
            newest.address,
        )
        self._address = newest.address.upper()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle manual setup by picking from discovered Truma panels."""
        if user_input is not None:
            name = user_input[CONF_ADDRESS]
            info = self._discovered[name]
            await self.async_set_unique_id(name, raise_on_progress=False)
            self._abort_if_unique_id_configured(updates={CONF_ADDRESS: info.address})
            self._name = name
            self._address = info.address
            return await self._async_warn_then_pair()

        configured_names = self._async_current_ids()
        await self._collect_discovered(configured_names)
        if not self._discovered:
            # Nothing that can be keyed. On a scanner that is not actively
            # scanning that is the normal state, not an empty room: the panel
            # may well be advertising, and heard, and still have given no name
            # (bt.async_sweep_for_names). Ask for windows and keep looking
            # before telling the user there is nothing there -- this step is a
            # deliberate user action, so it is the one place worth waiting.
            # The stop condition watches the bus rather than this flow's own
            # state: collecting needs to ask BlueZ, which cannot be done from
            # inside a sweep's synchronous check.
            await async_sweep_for_names(
                self.hass, until=partial(any_panel_named, self.hass)
            )
            await self._collect_discovered(configured_names)

        if not self._discovered:
            return self.async_abort(reason="no_devices_found")

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required(CONF_ADDRESS): vol.In(sorted(self._discovered))}
            ),
        )

    async def _collect_discovered(self, configured_names: set[str]) -> None:
        """Fold every keyable panel advert heard so far into ``_discovered``."""
        for info in async_discovered_service_info(self.hass):
            if not is_panel_advert(info):
                continue
            # Same reasoning as async_step_bluetooth: a panel is identified by
            # its service UUID or its name, but only a real name can key it --
            # from this advert, or failing that from what BlueZ remembers for
            # the address, which is all a bonded panel leaves us.
            name = advert_name(info) or await async_known_name(info.address)
            if name is None or name in configured_names:
                continue
            # dedupe by stable name; keep the most recent advertisement
            self._discovered[name] = info

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Re-pair an already-configured panel (when the bond is lost)."""
        entry = self._get_reconfigure_entry()
        self._name = entry.data[CONF_NAME]
        self._address = entry.data[CONF_ADDRESS]
        return await self.async_step_pair()

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Re-pair when connecting keeps failing with the panel in range.

        Started by the coordinator (see ``_note_failure_in_range``): the panel
        keeps about four bonds and drops the oldest when another phone is
        added. The step that follows is the same pairing step as setup.
        """
        self._name = entry_data[CONF_NAME]
        self._address = entry_data[CONF_ADDRESS]
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_pair()

    async def async_step_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Perform the one-time Just Works bond with the panel.

        Shows an instruction step; on submit, drives pairing (fast if the panel
        is already bonded). Re-shows with an error if the bond does not take.
        Shared by initial setup and reconfigure (re-pair).
        """
        assert self._name is not None and self._address is not None
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {"name": self._name, "slots": ""}
        if user_input is not None:
            bonded, client = False, None
            uses: list = []
            # One dialler at a time: the running session and the pairing would
            # otherwise compete for the panel and take turns failing.
            entry = self._repair_entry()
            unloaded = False
            try:
                if entry is not None and entry.state is ConfigEntryState.LOADED:
                    self.hass.data.setdefault(DOMAIN, {}).setdefault(
                        CLOSE_ON_UNLOAD, set()
                    ).add(entry.entry_id)
                    unloaded = await self.hass.config_entries.async_unload(
                        entry.entry_id
                    )
                bonded, client = await ensure_bonded(
                    self.hass,
                    self._name,
                    self._address,
                    adapter_path=self._connectable_adapter_path(),
                    timeout=_PAIR_TIMEOUT,
                    may_forget_bond=bool(user_input.get(CONF_FORGET_BOND)),
                )
            except Exception:  # noqa: BLE001 - surface as a flow error, not a crash
                LOGGER.exception("Truma pairing error")
            finally:
                # Read the slots now, before the entry is put back and its own
                # session takes one again.
                uses = [] if bonded else async_slot_uses(self.hass)
                # Put the entry back unless it bonded: then the reload that ends
                # the flow loads it, and that setup adopts the handed-over link.
                # Loading it here as well would dial the panel a second time.
                if (
                    unloaded
                    and not bonded
                    and entry.state is ConfigEntryState.NOT_LOADED
                ):
                    await self.hass.config_entries.async_setup(entry.entry_id)
            if bonded:
                if client is not None:
                    # Hand the live pairing connection to the coordinator that
                    # async_setup_entry is about to create, so the session runs
                    # on it instead of reconnecting (which wedges the RPA).
                    self.hass.data.setdefault(DOMAIN, {}).setdefault(
                        "pending_clients", {}
                    )[self._address.upper()] = client
                data = {CONF_ADDRESS: self._address, CONF_NAME: self._name}
                if self.source == SOURCE_RECONFIGURE:
                    return self.async_update_reload_and_abort(
                        self._get_reconfigure_entry(), data_updates=data
                    )
                if self.source == SOURCE_REAUTH:
                    return self.async_update_reload_and_abort(
                        self._get_reauth_entry(), data_updates=data
                    )
                return self.async_create_entry(title=self._name, data=data)
            errors["base"] = "pairing_failed"
            self._pairing_failed = True
            # A proxy with every connection slot taken fails the connect
            # before the panel is reached, and that looks like a range problem
            # in the log (issue #28). Say so when it is the case.
            if uses:
                LOGGER.warning(
                    "Truma %s: pairing failed; Bluetooth connection slots: %s",
                    self._name,
                    "; ".join(
                        f"{use.describe()} ({', '.join(use.allocated) or 'none listed'})"
                        for use in uses
                    ),
                )
            if all_full(uses):
                errors["base"] = "no_free_slots"
                placeholders["slots"] = ", ".join(use.describe() for use in uses)

        # The consent is only offered once pairing has failed: most pairings
        # never need it, and it drops a bond that may still be good.
        schema = (
            vol.Schema({vol.Optional(CONF_FORGET_BOND, default=False): bool})
            if self._pairing_failed
            else None
        )
        return self.async_show_form(
            step_id="pair",
            data_schema=schema,
            errors=errors,
            description_placeholders=placeholders,
        )

    def _repair_entry(self) -> ConfigEntry | None:
        """The entry being re-paired, or None when a panel is being added."""
        if self.source == SOURCE_RECONFIGURE:
            return self._get_reconfigure_entry()
        if self.source == SOURCE_REAUTH:
            return self._get_reauth_entry()
        return None

    def _connectable_adapter_path(self) -> str | None:
        """BlueZ adapter object path of the connectable route to the panel.

        Scopes pairing to the adapter HA will actually connect through. Returns
        None for proxy-backed devices (no local BlueZ adapter).

        Resolve the panel the way every other connection does -- by name, over
        whichever RPA it is currently advertising -- rather than by its identity
        address. The panel is almost never connectable *at* its identity
        address, so looking that up returned None, and an unscoped bond search
        then matched a stale bond on a different (even HA-disabled) adapter and
        reported "already bonded" without the panel ever being involved.
        """
        if self._name is None:
            return None
        # local_only: an adapter path is a BlueZ notion, and only a local
        # adapter's device carries one. Asking for any device would hand back
        # the proxy's view of the same address on a host that has both, and
        # this would answer "no adapter" for a panel BlueZ can plainly see.
        device = async_resolve_device(self.hass, self._name, local_only=True)
        details = getattr(device, "details", None)
        if isinstance(details, dict):
            path = details.get("path")
            if isinstance(path, str) and path.startswith("/org/bluez/"):
                return path.rsplit("/", 1)[0]
        if self._address is None:
            return None
        device = async_ble_device_from_address(
            self.hass, self._address, connectable=True
        )
        details = getattr(device, "details", None)
        if isinstance(details, dict):
            path = details.get("path")
            if isinstance(path, str) and path.startswith("/org/bluez/"):
                return path.rsplit("/", 1)[0]
        return None

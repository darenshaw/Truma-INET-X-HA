"""The choices offered for a Bluetooth proxy on too old an ESPHome version."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.repairs import RepairsFlow
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN
from .proxies import async_proxy_update_entity, async_proxy_users, async_proxy_versions
from .requirements import MIN_ESPHOME, async_dongle_could_take_over, plain_name


class OldProxyFlow(RepairsFlow):
    """Update the proxy, use a dongle in its place, or carry on."""

    def __init__(self, issue_id: str, entry_id: str) -> None:
        self._issue = issue_id
        self._entry_id = entry_id

    def _names(self) -> dict[str, str]:
        """What the texts name, read afresh: the proxy may have changed."""
        proxy = next(
            (
                p
                for p in async_proxy_versions(self.hass) or ()
                if p["entry_id"] == self._entry_id
            ),
            {},
        )
        return {
            "proxy": plain_name(proxy.get("name")),
            "version": str(proxy.get("version")),
            "min_esphome": MIN_ESPHOME,
            "users": ", ".join(async_proxy_users(self.hass, self._entry_id)) or "-",
        }

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> Any:
        """Offer only what would work on this Home Assistant."""
        options = ["update_steps"]
        if async_proxy_update_entity(self.hass, self._entry_id, MIN_ESPHOME):
            options.insert(0, "update_now")
        if async_dongle_could_take_over(self.hass):
            options.append("turn_off")
        options.append("ignore")
        return self.async_show_menu(
            step_id="init",
            menu_options=options,
            description_placeholders=self._names(),
        )

    def _form(self, step_id: str) -> Any:
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema({}),
            description_placeholders=self._names(),
        )

    async def async_step_update_now(
        self, user_input: dict[str, Any] | None = None
    ) -> Any:
        """Start the update Home Assistant offers, once confirmed."""
        if user_input is None:
            return self._form("update_now")
        entity_id = async_proxy_update_entity(self.hass, self._entry_id, MIN_ESPHOME)
        if entity_id is None:
            return self.async_abort(reason="update_gone")
        # Building the firmware takes minutes, so it is not waited for. An
        # abort leaves the repair up until a check sees the new version.
        await self.hass.services.async_call(
            "update", "install", {"entity_id": entity_id}, blocking=False
        )
        return self.async_abort(reason="update_started")

    async def async_step_update_steps(
        self, user_input: dict[str, Any] | None = None
    ) -> Any:
        """Say how to update it by hand."""
        if user_input is None:
            return self._form("update_steps")
        return self.async_abort(reason="clears_itself")

    async def async_step_turn_off(
        self, user_input: dict[str, Any] | None = None
    ) -> Any:
        """Disable the proxy's ESPHome entry, once confirmed."""
        if user_input is None:
            return self._form("turn_off")
        await self.hass.config_entries.async_set_disabled_by(
            self._entry_id, ConfigEntryDisabler.USER
        )
        return self.async_create_entry(data={})

    async def async_step_ignore(self, user_input: dict[str, Any] | None = None) -> Any:
        """Carry on with it as it is."""
        ir.async_ignore_issue(self.hass, DOMAIN, self._issue, True)
        return self.async_abort(reason="ignored")


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None
) -> RepairsFlow:
    """The flow for one of our repairs; only the proxy one is fixable."""
    return OldProxyFlow(issue_id, str((data or {})["entry_id"]))

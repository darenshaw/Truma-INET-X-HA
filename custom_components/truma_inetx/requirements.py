"""Checks that this Home Assistant has what the panel needs, and remembers it.

Issue #28 took days of asking which ESPHome version a proxy ran, and when that
had changed. This looks at the Home Assistant version, the Linux kernel and the
Bluetooth adapters and proxies, warns about what is known not to work well, and
keeps a short record of what it found on the first day and at every change
since, with how the connection fared on each.

It only ever warns. An older setup may work, so nothing here blocks a pairing,
and nothing here touches the link to the panel. Best effort throughout: what
cannot be read is recorded as not known, never as a problem.
"""

from __future__ import annotations

import platform
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant

from .const import DOMAIN, LOGGER

# The entity platforms import AddConfigEntryEntitiesCallback, new in 2025.3.
# Keep hacs.json in step.
MIN_HOME_ASSISTANT = "2025.3.0"
# See docs/connectivity.md, "Running a proxy", for what each earlier one does.
MIN_ESPHOME = "2026.12.0"
# From here the kernel dials the panel's identity address, which it ignores.
KERNEL_NEEDS_PROXY = "6.19"

# Problem codes. Each is also a config flow step and, all but the last, a
# repair, so the texts live in strings.json under these names.
OLD_HOME_ASSISTANT = "old_home_assistant"
OLD_PROXY = "old_proxy"
DONGLE_KERNEL = "dongle_kernel"
LISTEN_ONLY = "listen_only"
INSTALL_STEPS = (OLD_HOME_ASSISTANT, OLD_PROXY, DONGLE_KERNEL, LISTEN_ONLY)

LEARN_MORE = (
    "https://github.com/darenshaw/truma-inet-x-ha/blob/main/docs/connectivity.md"
)

STORAGE_VERSION = 1
# The first check is always kept, so this is that one and the latest 19.
RECORDS_KEPT = 20
# After a restart the proxies take a while to appear; looking sooner would
# record them as gone and back again.
_STARTUP_DELAY = 300  # seconds
_CHECK_EVERY = timedelta(hours=1)
_SAVE_DELAY = 60  # seconds

_ADDRESS = re.compile(r"\s*\(?(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\)?")
# What makes two checks different. Anything that comes and goes by itself,
# such as who hears the panel, must stay out of it.
_COMPARED = (
    "integration_version",
    "home_assistant",
    "linux_kernel",
    "local_adapters",
    "proxies",
)


def version_tuple(text: Any) -> tuple[int, int, int] | None:
    """``2026.12.0b3`` or ``6.12.47-haos`` as numbers; None if it is neither."""
    match = re.match(r"\s*v?(\d+)\.(\d+)(?:\.(\d+))?", str(text or ""))
    return tuple(int(part or 0) for part in match.groups()) if match else None


def is_older(version: Any, minimum: str) -> bool:
    """Whether ``version`` is below ``minimum``. One that can't be read is not."""
    found = version_tuple(version)
    return found is not None and found < version_tuple(minimum)


def plain_name(name: Any) -> str:
    """An adapter's name without the Bluetooth address Home Assistant adds."""
    return _ADDRESS.sub("", str(name or "")).strip() or "unnamed"


def _scanners() -> list[Any] | None:
    """Every adapter and proxy Home Assistant is listening with, or None."""
    try:
        from habluetooth import get_manager

        return list(get_manager().async_current_scanners())
    except Exception:  # noqa: BLE001
        LOGGER.debug("Truma: could not list the Bluetooth adapters", exc_info=True)
        return None


def _kernel() -> str | None:
    return platform.release() if platform.system() == "Linux" else None


def async_snapshot(hass: HomeAssistant) -> dict[str, Any]:
    """What this Home Assistant has right now, with no address in it."""
    from homeassistant.const import __version__ as ha_version

    from .bt import is_remote_scanner
    from .proxies import async_proxy_versions

    proxies = async_proxy_versions(hass)
    scanners = _scanners()
    local = can_connect = None
    if scanners is not None:
        local = sorted(
            plain_name(getattr(s, "name", None))
            for s in scanners
            if not is_remote_scanner(s)
        )
        can_connect = sum(bool(getattr(s, "connectable", False)) for s in scanners)
    return {
        "home_assistant": ha_version,
        "linux_kernel": _kernel(),
        "local_adapters": local,
        "proxies": None
        if proxies is None
        else sorted(
            (
                {"name": plain_name(p["name"]), "esphome_version": p["version"]}
                for p in proxies
            ),
            key=lambda p: (p["name"], str(p["esphome_version"])),
        ),
        "adapters_heard_from": None if scanners is None else len(scanners),
        "adapters_that_can_connect": can_connect,
    }


def problems(snapshot: dict[str, Any]) -> list[str]:
    """The codes of everything in ``snapshot`` worth a warning."""
    found = []
    if is_older(snapshot["home_assistant"], MIN_HOME_ASSISTANT):
        found.append(OLD_HOME_ASSISTANT)
    if any(
        is_older(p["esphome_version"], MIN_ESPHOME) for p in snapshot["proxies"] or ()
    ):
        found.append(OLD_PROXY)
    kernel = snapshot["linux_kernel"]
    if (
        snapshot["local_adapters"]
        # A proxy beside it carries the link instead, so only a dongle on its
        # own is a problem. ``None`` is "could not tell", not "no proxy".
        and snapshot["proxies"] == []
        and version_tuple(kernel) is not None
        and not is_older(kernel, KERNEL_NEEDS_PROXY)
    ):
        found.append(DONGLE_KERNEL)
    if snapshot["adapters_heard_from"] and not snapshot["adapters_that_can_connect"]:
        found.append(LISTEN_ONLY)
    return found


def placeholders(snapshot: dict[str, Any]) -> dict[str, str]:
    """What the texts for the problems name."""
    return {
        "home_assistant": str(snapshot["home_assistant"]),
        "min_home_assistant": MIN_HOME_ASSISTANT,
        "min_esphome": MIN_ESPHOME,
        "kernel": str(snapshot["linux_kernel"]),
        "proxies": ", ".join(
            f"{p['name']} ({p['esphome_version']})"
            for p in snapshot["proxies"] or ()
            if is_older(p["esphome_version"], MIN_ESPHOME)
        ),
    }


def async_install_check(hass: HomeAssistant) -> tuple[list[str], dict[str, str]]:
    """The problems to show before a first pairing, and the names in them."""
    try:
        snapshot = async_snapshot(hass)
        return problems(snapshot), placeholders(snapshot)
    except Exception:  # noqa: BLE001 - a warning must never stop a pairing
        LOGGER.debug("Truma: could not check the requirements", exc_info=True)
        return [], {}


def async_dongle_could_take_over(hass: HomeAssistant) -> bool:
    """Whether a local adapter could carry the panel in a proxy's place."""
    from .bt import is_remote_scanner

    kernel = _kernel()
    if kernel is not None and not is_older(kernel, KERNEL_NEEDS_PROXY):
        return False
    return any(
        getattr(s, "connectable", False) and not is_remote_scanner(s)
        for s in _scanners() or ()
    )


def _async_sync_issues(hass: HomeAssistant, snapshot: dict[str, Any]) -> None:
    """Raise a repair for each problem there is, and drop those there are not."""
    from homeassistant.helpers import issue_registry as ir

    from .proxies import async_proxy_versions

    found = problems(snapshot)
    names = placeholders(snapshot)
    wanted: dict[str, dict[str, Any]] = {
        code: {"translation_key": code, "is_fixable": False}
        for code in (OLD_HOME_ASSISTANT, DONGLE_KERNEL)
        if code in found
    }
    # One per proxy, because each is fixed by itself.
    proxies = async_proxy_versions(hass)
    for proxy in proxies or ():
        if is_older(proxy["version"], MIN_ESPHOME):
            wanted[f"{OLD_PROXY}_{proxy['entry_id']}"] = {
                "translation_key": OLD_PROXY,
                "is_fixable": True,
                "data": {"entry_id": proxy["entry_id"]},
                "extra": {
                    "proxy": plain_name(proxy["name"]),
                    "version": str(proxy["version"]),
                },
            }
    for issue_id, issue in wanted.items():
        extra = issue.pop("extra", {})
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue_id,
            severity=ir.IssueSeverity.WARNING,
            translation_placeholders=names | extra,
            learn_more_url=LEARN_MORE,
            **issue,
        )
    for issue_id in _own_issues(hass):
        # Proxies that could not be read are not proxies that were updated.
        if issue_id not in wanted and not (
            proxies is None and issue_id.startswith(OLD_PROXY)
        ):
            ir.async_delete_issue(hass, DOMAIN, issue_id)


def _own_issues(hass: HomeAssistant) -> list[str]:
    from homeassistant.helpers import issue_registry as ir

    return [
        issue_id
        for domain, issue_id in list(ir.async_get(hass).issues)
        if domain == DOMAIN
        and issue_id.startswith((OLD_HOME_ASSISTANT, OLD_PROXY, DONGLE_KERNEL))
    ]


def _store(hass: HomeAssistant, entry_id: str) -> Any:
    from homeassistant.helpers.storage import Store

    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.requirements.{entry_id}")


async def async_remove(hass: HomeAssistant, entry_id: str) -> None:
    """Drop the record with its panel, and the repairs with the last panel."""
    from homeassistant.helpers import issue_registry as ir

    await _store(hass, entry_id).async_remove()
    if any(e.entry_id != entry_id for e in hass.config_entries.async_entries(DOMAIN)):
        return
    for issue_id in _own_issues(hass):
        ir.async_delete_issue(hass, DOMAIN, issue_id)


class RequirementsWatch:
    """Checks now and then for one panel, and keeps the record of it."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        connected: Callable[[], bool],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.hass = hass
        self._store = _store(hass, entry_id)
        self._connected = connected
        self._clock = clock
        self.records: list[dict[str, Any]] = []
        self._version: str | None = None
        self._checked = False
        # Connects and drops from before the first check of this run. They
        # belong to what that check finds, which an update may have changed.
        self._early: list[tuple[str, str, str | None]] = []
        self._unsubs: list[Callable[[], None]] = []

    async def async_start(self) -> None:
        """Load the record and arrange the checks. Never raises."""
        try:
            from homeassistant.core import CoreState
            from homeassistant.helpers.event import (
                async_call_later,
                async_track_time_interval,
            )
            from homeassistant.loader import async_get_integration

            self._version = str(
                (await async_get_integration(self.hass, DOMAIN)).version
            )
            data = await self._store.async_load() or {}
            self.records = [r for r in data.get("records", []) if isinstance(r, dict)]
            self._unsubs.append(
                async_track_time_interval(self.hass, self._async_tick, _CHECK_EVERY)
            )
            if self.hass.state is CoreState.running:
                await self.async_check()
            else:
                self._unsubs.append(
                    async_call_later(self.hass, _STARTUP_DELAY, self._async_tick)
                )
        except Exception:  # noqa: BLE001 - a record must never cost a setup
            LOGGER.debug("Truma: could not start the requirements check", exc_info=True)

    def async_stop(self) -> None:
        """Stop checking."""
        while self._unsubs:
            self._unsubs.pop()()

    async def _async_tick(self, _now: Any) -> None:
        await self.async_check()

    async def async_check(self) -> None:
        """Look, warn or stop warning, and record what changed. Never raises."""
        try:
            snapshot = async_snapshot(self.hass)
            self._note(snapshot)
            _async_sync_issues(self.hass, snapshot)
        except Exception:  # noqa: BLE001
            LOGGER.debug("Truma: the requirements check failed", exc_info=True)

    def _note(self, snapshot: dict[str, Any]) -> None:
        now = self._clock().isoformat()
        record = {
            "since": now,
            "integration_version": self._version,
            **snapshot,
            "problems": problems(snapshot),
            "connected_via": None,
            "last_connected": None,
            "drops": 0,
        }
        last = self.records[-1] if self.records else None
        if last is None or any(last.get(k) != record[k] for k in _COMPARED):
            self.records.append(record)
            if len(self.records) > RECORDS_KEPT:
                del self.records[1]
        self._checked = True
        for event in self._early:
            self._apply(*event)
        self._early.clear()
        if self._connected():
            self.records[-1]["last_connected"] = now
        self._save()

    def note_connection(self, up: bool, via: str | None = None) -> None:
        """Count a connect or a drop towards the setup it happened on."""
        event = ("up" if up else "down", self._clock().isoformat(), via)
        if not self._checked:
            self._early = [*self._early, event][-100:]
            return
        self._apply(*event)
        self._save()

    def _apply(self, kind: str, at: str, via: str | None) -> None:
        record = self.records[-1]
        # Either way the panel was connected at that moment.
        record["last_connected"] = at
        if kind == "up":
            record["connected_via"] = plain_name(via) if via else None
        else:
            record["drops"] = int(record.get("drops", 0)) + 1

    def _save(self) -> None:
        self._store.async_delay_save(lambda: {"records": self.records}, _SAVE_DELAY)

    def as_dict(self) -> dict[str, Any]:
        """For the diagnostics download: the minimums, now, and the record."""
        try:
            now = async_snapshot(self.hass)
            now["problems"] = problems(now)
        except Exception:  # noqa: BLE001
            now = None
        return {
            "minimum_home_assistant": MIN_HOME_ASSISTANT,
            "minimum_esphome": MIN_ESPHOME,
            "now": now,
            # Oldest first. The first is the day the panel was added, or the
            # first run of a version with this check.
            "record": [dict(record) for record in self.records],
        }

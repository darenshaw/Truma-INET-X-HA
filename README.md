> **This is a modified copy of [rpodgorny/hass-truma-inetx](https://github.com/rpodgorny/hass-truma-inetx)**
> (GPL-3.0), based on its 0.9.0b25, with support for an **Alde Compact 3020 and 3030 as well as the Truma Combi D**
> behind a Truma iNet X panel: electric heating in 1 / 2 / 3 kW steps, gas and
> hot-water switches, energy source priority, outside temperature and an
> air-heating flag. A Alde 3020 and 3030 behaves exactly as upstream.
>
> **Every entity on an Alde setup, what it does, and how to set the temperature:
> [Alde Compact 3020](docs/alde-3020.md).**
>
> **Two dashboard cards ship with it**, nothing extra to install: the
> **Truma climate dial** thermostat, and **Truma climate dial (custom)**, which
> adds a power button, an optional HVAC mode row and up to two rows of
> switch/select/button tiles. See [dashboard cards](docs/card.md).
>
> **New in 3.6.0: Home Assistant timers.** Up to ten heating and hot water
> timers with start and end times, days, temperature, energy priority,
> electric level and gas, edited in place on the **Truma timers** card. They
> set things once at the start and switch off at the end, so the Alde's load
> monitor and manual changes are never overridden. They sit on their own
> **Timers (HA)** device with an **All timers** master switch, and the
> **Set timer** / **Delete timer** actions manage them from scripts and
> automations. See [timers card](docs/card.md#timers-card).
>
> ![Truma timers card](docs/images/truma-timers-card.png)
>
> The Alde changes have been offered upstream. Please report problems with
> this build [here](https://github.com/darenshaw/truma-inet-x-to-alde-3020/issues).

# Truma iNet X (Alde 3020) — Home Assistant integration

[![HACS: custom](https://img.shields.io/badge/HACS-custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories)
[![Validate](https://github.com/darenshaw/truma-inet-x-to-alde-3020/actions/workflows/validate.yml/badge.svg)](https://github.com/darenshaw/truma-inet-x-to-alde-3020/actions/workflows/validate.yml)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)

Local push integration for the **Truma iNet X** control panel over Bluetooth LE.
Heating, water heating, electric level, diesel burner, fan, timers, air conditioning (if fitted and linked to Alde Controller) and faults — whatever the vehicle's bus reports. No
cloud, no Truma account, no LIN wiring.

Developed against an iNet X driving a **Alde 3030 plus Control panel with Alde 3030 boiler fitted**. Other Truma appliances
speak the same protocol but are untested; reports welcome.

> ### ⚠️ Updating from 0.8.x: **every entity id changes**
>
> The 0.9.0 betas moved each entity onto the bus device that reports it, so the
> unique id now carries a device address, and **there is no migration**: old
> entities linger as `unavailable`, history does not carry over, automations and
> dashboards need repointing, and hand-enabled entities come back disabled.
>
> Tidiest route is to **delete the config entry and set it up again from
> scratch** — not necessary, but it trades the cleanup for one re-pairing.
> Details and the rest of the fallout: [upgrading](docs/upgrading.md).

## What you need

Either a **local Bluetooth adapter** on a host whose kernel resolves the
panel's rotating address (Linux below 6.19), or an **ESPHome Bluetooth proxy**
on stock `esp-idf` firmware, which works on any host. Neither is a fallback for
the other — which you have decides. On kernel 6.19+ a local adapter usually
does not work: [reaching the panel](docs/connectivity.md) has the kernel
commits, the proxy config and how Home Assistant picks the path.

## Install

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=darenshaw&repository=truma-inet-x-to-alde-3020&category=integration)

Or by hand: HACS → ⋮ → **Custom repositories** → add
`https://github.com/darenshaw/truma-inet-x-to-alde-3020` as category **Integration**,
install **Truma iNet X (Alde 3020)**, restart Home Assistant. Without HACS, copy
`custom_components/truma_inetx/` into `config/custom_components/` and restart.

## Pair

The panel uses **Just Works** pairing and bonds only while its add-device
screen is up:

1. Put the panel **freshly** into add-device mode (Truma iNet X app, or at the
   panel).
2. Settings → Devices & Services: the panel should be discovered. Otherwise
   **+ Add Integration** → *Truma iNet X (Alde 3020)*.
3. Press **Submit once**. Repeated submits make the panel need re-arming.

Usually done in seconds. If not — the panel stores only ~4 bonds and rejects
new ones when full: [pairing](docs/pairing.md).

## Supported hardware

The integration talks to whatever the iNet X panel reports on its bus, so the
list below is what has been seen, not a hard limit. Anything that has reported
shows up as its own device under the panel, named by the hardware (for example
*Combi 6 E* or *EBL25x 5*).

✅ measured on a real vehicle · 🟡 mapped from another project's testing, not yet
seen with this integration · 🔵 tested on the original
[hass-truma-inetx](https://github.com/rpodgorny/hass-truma-inetx) integration this
build is based on · ⚪ same family and protocol, expected to work, no
report yet

### Heaters and boilers

| Hardware | Fuel | Status |
|---|---|---|
| **Alde Compact 3020 HE / 3030** | Gas + electric (1 / 2 / 3 kW) | ✅ the developer's own van |
| **Truma Combi 4 / 6** | Gas | ✅ Combi 4 ([#22](https://github.com/rpodgorny/hass-truma-inetx/issues/22), [#24](https://github.com/rpodgorny/hass-truma-inetx/issues/24)) · ⚪ Combi 6 |
| **Truma Combi 4 E / 6 E** | Gas + electric (900 / 1800 W) | 🔵 (Combi 6 E measured in [#15](https://github.com/rpodgorny/hass-truma-inetx/issues/15)) |
| **Truma Combi D 4 / D 6** | Diesel | 🔵 (Combi D 4 GEN2 measured) |
| **Truma Combi D 4 E / D 6 E** | Diesel + electric | 🔵 |

### Air conditioning

| Hardware | Status |
|---|---|
| **Dometic FreshJet 2200** (roof unit) | ✅ ([#23](https://github.com/rpodgorny/hass-truma-inetx/issues/23)) |
| **Truma Aventa Compact Plus** 2nd gen | 🟡 dehumidifying and ambient light, from [esphome-truma-inetx](https://github.com/Moormerlander/esphome-truma-inetx) |
| Other Truma Aventa models | ⚪ |

### Power units, tanks and gas

| Hardware | Status |
|---|---|
| **Schaudt EBL** electrical block | ✅ ([#23](https://github.com/rpodgorny/hass-truma-inetx/issues/23)) |
| **Nordelettronica NE315** Gen2 | 🟡 leisure battery, D+, 12 V supply, from [esphome-truma-inetx](https://github.com/Moormerlander/esphome-truma-inetx) |
| **Truma LevelControl** gas bottle sensors | ✅ two bottles, named per bottle |
| Fresh and grey water tank sensors | ⚪ mapped, no report yet |

Have something not listed, or marked ⚪? Please [open an issue](https://github.com/darenshaw/truma-inet-x-to-alde-3020/issues)
with what the device page shows, so it can be moved up the list.

## What you get

The panel is a gateway, not a heater remote, so Home Assistant gets the bus:
the panel is a hub device and every appliance that has published something —
heater, air conditioner, electrical block — appears below it
with its own entities. Two of a kind therefore work: and cooling reaches the roof unit rather than the heater.

One `climate` entity drives heating, cooling and venting, with the control the
current mode actually uses. Around it: temperatures, tank levels, gas bottles,
batteries, shore power, faults with a reset button, on/off switches for the panel's
timers with each timer's schedule and a count of the active ones, display settings, a temperature offset, and a set of diagnostic sensors. Entities appear only
once the hardware behind them reports, so a vehicle without a tank gets no tank
sensor. To see everything the integration can map anyway, turn off **Only create
entities for detected hardware** under **Configure**: see
[showing every mapped entity](docs/entities.md#showing-every-mapped-entity).
They also survive a restart with the vehicle out of range: the last known bus is
saved, so they come back as unavailable rather than missing.

Full table: [entities](docs/entities.md). Why the devices are shaped this way,
and what has been measured on which vehicle: [the bus model](docs/bus.md).

A **thermostat card** ships with the integration — dial sets temperature while
heating, fan speed while venting. Nothing to install: edit a dashboard, **+ Add
card**, search *Truma*. A second card, **Truma climate dial (custom)**, adds a
power button and up to two rows of switch/select buttons beneath the dial.
Details: [dashboard card](docs/card.md).

**Screen Shots of built-in cards**

<img width="1166" height="731" alt="image" src="https://github.com/user-attachments/assets/6798d786-23ba-4dca-8c69-dd4e96902283" />


## When something is wrong

⋮ → **Download diagnostics** on the device page dumps the whole bus, every
address with everything it published and what the panel says each parameter
*is*. That is the evidence any issue report needs:
[diagnostics](docs/diagnostics.md). It can be read back offline with
`tools/dump_bus.py`.

Reconnects can still wedge for minutes and clear by themselves; that and the
rest are in [known limitations](docs/limitations.md).

## Docs

- [Alde Compact 3020](docs/alde-3020.md) — every entity on an Alde setup, and setting the temperature
- [Upgrading from 0.8.x](docs/upgrading.md) — the entity rename, and what to do
- [Reaching the panel](docs/connectivity.md) — RPA, kernels, proxies, addresses
- [Pairing](docs/pairing.md) — the finicky bits, and where a bond lives
- [Entities](docs/entities.md) — every entity, and what the panel withholds
- [The bus model](docs/bus.md) — devices, naming, measurements, read-only calls
- [Dashboard card](docs/card.md)
- [Diagnostics](docs/diagnostics.md)
- [Known limitations](docs/limitations.md)
- [Development](docs/development.md) — bench dumps without HA, tests
- [`dumps/`](dumps/README.md) — real diagnostics downloads, per vehicle
- [Changelog](CHANGELOG.md)
- [Credits and licensing](docs/licensing.md)

## Licence

GPL-3.0 ([LICENSE](LICENSE)), except the vendored protocol code in
`custom_components/truma_inetx/truma/` and the Truma artwork — see
[credits and licensing](docs/licensing.md). "Truma" and the Truma iNet X mark
are trademarks of Truma Gerätetechnik GmbH & Co. KG; this project is not
affiliated with or endorsed by Truma.

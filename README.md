<p align="center"><img src="docs/images/banner.png" alt="Truma iNet X for HA: Truma Combi boilers, Truma AC and Alde Compact 3020 / 3020 Plus over Bluetooth" width="100%"></p>

> [!IMPORTANT]
> **Using an ESP32 Bluetooth proxy with this integration is still in beta testing.**
> Want to take part? Go to
> [Beta versions](https://github.com/darenshaw/truma-inet-x-ha#beta-versions).

> [!WARNING]
> **Van light switches are still in beta testing.** Internal lights and
> External lights only appear if your panel reports them, and switching them
> has not been tried on a van yet. If you have them, please
> [tell us whether they work](https://github.com/darenshaw/truma-inet-x-ha/issues).
>
> **Check what else is on your light circuit first.** Turning the lights off
> may also cut the power to anything wired into it, such as an ESP32. If that
> ESP32 is your Bluetooth proxy, Home Assistant loses the panel and can't turn
> the lights back on. You'd have to use the panel or the van's own switch.
> Power your proxy from a supply that stays on.

> **This is a modified copy of [rpodgorny/hass-truma-inetx](https://github.com/rpodgorny/hass-truma-inetx)**
> (GPL-3.0), based on its 0.9.0b25. It works with **Truma Combi boilers**
> (Combi 4 / 6, E, D and D E, see [supported hardware](#supported-hardware)) and
> adds support for an **Alde Compact 3020 and 3020 Plus** behind a Truma iNet X panel:
> electric heating in 1 / 2 / 3 kW steps, gas and hot-water switches, energy
> source priority, outside temperature and an air-heating flag. A user
> reports 3.8 working on a **Truma Combi 6 E**.
>
> **Alde heaters also need an Alde 3020 or 3030 control panel**, alongside the Truma
> iNet X panel.
>
> **Every entity on an Alde setup, what it does, and how to set the temperature:
> [Alde Compact 3020](docs/alde-3020.md).**
>
> **Two dashboard cards ship with it**, nothing extra to install: the
> **Truma climate dial** thermostat, and **Truma climate dial (custom)**, which
> adds a power button, an optional HVAC mode row and up to two rows of
> switch/select/button tiles. See [dashboard cards](docs/card.md).
>
> **New in 3.6.0 (beta): Home Assistant timers.** Up to ten heating and hot water
> timers with start and end times, days, temperature, energy priority,
> electric level and gas, edited in place on the **Truma timers** card. They
> set things once at the start and switch off at the end, so the heater's own
> load handling (such as the Alde's load monitor) and manual changes are never
> overridden. They sit on their own
> **Timers (HA)** device with an **All timers** master switch, and the
> **Set timer** / **Delete timer** actions manage them from scripts and
> automations. See [timers card](docs/card.md#timers-card).
>
> ![Truma timers card](docs/images/truma-timers-card.png)
>
> The Alde changes have been offered upstream. Please report problems with
> this build [here](https://github.com/darenshaw/truma-inet-x-ha/issues).

# Truma iNet X for HA — Truma Combi and Alde boilers in Home Assistant

[![HACS: custom](https://img.shields.io/badge/HACS-custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories)
[![Validate](https://github.com/darenshaw/truma-inet-x-ha/actions/workflows/validate.yml/badge.svg)](https://github.com/darenshaw/truma-inet-x-ha/actions/workflows/validate.yml)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)

Local push integration for the **Truma iNet X** control panel over Bluetooth LE.
Heating, water heating, electric level, diesel burner, fan, timers, air conditioning (if fitted and linked to Alde Controller) and faults — whatever the vehicle's bus reports. No
cloud, no Truma account, no LIN wiring.

Works with **Truma Combi** boilers and **Alde Compact 3020 / 3020 Plus** boilers
behind an iNet X panel. Developed against an iNet X with an **Alde 3030 Plus
control panel and an Alde Compact 3020 HE boiler**, checked on a Truma
Combi 4, and reported working by a user on a Combi 6 E; see
[supported hardware](#supported-hardware) for what has been
measured on which boiler. An Alde also needs its own Alde 3020 or 3030 control
panel. Reports from other setups are welcome.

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

- **A Truma iNet X panel.**
- **For an Alde heater, an Alde 3020 or 3030 control panel as well.** A Truma Combi
  doesn't need one.

And one of these two to connect to the iNet X panel:

- **An ESP32 Bluetooth proxy running [our full code](#recommended-a-standalone-esp32-proxy).**
  It works on any Home Assistant system. A standard ESPHome proxy without the code can
  pair, but may not reconnect after a drop or restart.
- **A recognised Bluetooth adapter**, meaning one on
  [Home Assistant's lists](#choosing-bluetooth-hardware), with Home Assistant running on
  a Linux kernel below 6.19.

Please check you have all of this before reporting a connection problem.

On kernel 6.19+ a local adapter usually does not work: [reaching the panel](docs/connectivity.md) has the kernel
commits, the proxy config and how Home Assistant picks the path.

### Choosing Bluetooth hardware

**Best choice: a standalone ESPHome Bluetooth proxy**, meaning an ESP32 used only for
the Truma panel, within a few metres (about 10 ft) of it. It works whatever system Home
Assistant runs on, but is still in [beta testing](#beta-versions). Use the
[full code below](#recommended-a-standalone-esp32-proxy).

**Or a recognised Bluetooth adapter:** only on Linux kernels below 6.19 (see above).
Choose one from Home Assistant's lists of working adapters, not the unsupported one:

- [High-performance adapters](https://www.home-assistant.io/connectivity/bluetooth/#known-working-high-performance-adapters)
- [Other working adapters](https://www.home-assistant.io/connectivity/bluetooth/#known-working-adapters) (can be slow to connect)
- [Unsupported adapters](https://www.home-assistant.io/connectivity/bluetooth/#unsupported-adapters)

Use a shielded USB extension lead and a USB 2.0 port, as USB 3 can interfere
with Bluetooth.

**Shelly proxies won't work:** they only listen, and this integration has to
connect to the panel.

These lists are Home Assistant's general advice. The adapters on them have not
all been tested with a Truma panel.

**Tested by the developer:** a USB adapter with a CSR8510 A10 chip, on Home
Assistant OS (Linux kernel 6.18), connected to an iNet X panel with an Alde
Compact 3020 HE.

**Also tested by the developer:** an M5Stack Atom as an ESPHome Bluetooth proxy, with the
`on_boot:` part of the [code below](#recommended-a-standalone-esp32-proxy).

**Tested by a user:** an ESPHome Bluetooth proxy on an ESP32 NodeMCU
WROOM-32 board (CP2102 USB chip, USB-C), connected to an iNet X panel with a
Truma Combi D 6 E. The panel was paired fresh with this integration through the
proxy and everything works.

### Recommended: a standalone ESP32 proxy

> [!IMPORTANT]
> **The `on_boot:` code is needed.** Without it, the panel can stop accepting the ESP32
> after any drop or restart, and Truma stays offline until you switch the panel off and
> on. A standard ESPHome proxy doesn't include it.

Give the panel an ESP32 of its own, with no battery monitors or other Bluetooth devices
connecting through it. Use **ESPHome 2026.12.0 or later** and this full code:

```yaml
substitutions:
  name: truma-bluetooth-proxy
  friendly_name: Truma Bluetooth Proxy

esphome:
  name: ${name}
  friendly_name: ${friendly_name}
  # Stops this ESP32 giving the panel its identity key when it pairs.
  # Only affects pairings made after this is installed.
  on_boot:
    priority: -100
    then:
      - wait_until:
          condition:
            lambda: 'return esp32_ble::global_ble->is_active();'
      - lambda: |-
          uint8_t init_key = ESP_BLE_ENC_KEY_MASK;
          esp_err_t err = esp_ble_gap_set_security_param(ESP_BLE_SM_SET_INIT_KEY, &init_key, sizeof(init_key));
          if (err == ESP_OK) {
            ESP_LOGI("truma", "Identity key will not be shared when pairing");
          } else {
            ESP_LOGE("truma", "Could not stop sharing the identity key: %d", err);
          }

esp32:
  board: esp32dev        # change this to match your board
  framework:
    type: esp-idf

logger:

api:
  encryption:
    key: "PUT_YOUR_OWN_API_KEY_HERE"

ota:
  - platform: esphome

wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password

# Leave this empty: the default scan settings suit the panel best.
esp32_ble_tracker:

bluetooth_proxy:
  active: true
```

**Which `board:` to use**

| Device | `board:` | Status |
|---|---|---|
| **M5Stack Atom** (original ESP32) | `m5stack-atom` | ✅ the developer's own proxy, with the `on_boot:` part |
| **ESP32 NodeMCU WROOM-32** | `esp32dev` | ✅ paired and working for a user, before the `on_boot:` part was added |
| **M5Stack AtomS3** (ESP32-S3) | `m5stack-atoms3` | ⚪ the code builds for it, no report yet |

Change `board:` to match yours, and use your own API key and Wi-Fi details. If you're
updating an ESP32 that's already in Home Assistant, keep its existing `name:`, API key
and any `ota:` password.

The `on_boot:` part lets Truma reconnect by itself. It only works for pairings made after
it's installed, so **pair again** if the ESP32 was already paired. It may not stop the drop
itself, and it has been tested on one panel so far:
[what it does](docs/connectivity.md#the-identity-key-setting).

**Pairing: only this ESP32 should be on**

1. Leave only the new ESP32 on. Unplug every other Bluetooth proxy, and disable any
   built-in or USB Bluetooth adapter under Settings → Devices & services →
   **Bluetooth** (⋮ → **Disable**). Turn Bluetooth off on phones and tablets nearby.
2. If this ESP32 has been paired with the panel before, delete **every** entry for it
   from the panel's **Connected smartphones** list, then switch the panel off and on.
3. Put the panel in add-device mode **on the panel itself**, as your phone's Bluetooth
   is off.
4. In Home Assistant, add **Truma iNet X for HA**, or use ⋮ → **Reconfigure** if it's
   already set up, and press **Submit once**. If that fails, a box called
   **Clear the old pairing saved on my Bluetooth proxies** appears: tick it, put the
   panel back in add-device mode and submit again.
5. Once it's connected, check that **Connected via** on the panel's device page names
   the new ESP32. Then turn everything else back on.

**Why turn the others off?** The pairing is saved only on the adapter or proxy that made
it, and Home Assistant chooses which one to use. With just one on, it can't pick the
wrong one.

More detail: [running a proxy](docs/connectivity.md#running-a-proxy).

## Install

[![Open in Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=darenshaw&repository=truma-inet-x-ha&category=integration)

Or by hand, on Home Assistant 2026.11 or newer: **Settings → Marketplace → Add
from link** → `https://github.com/darenshaw/truma-inet-x-ha`, install **Truma
iNet X for HA**, restart Home Assistant. On 2026.10 or older: HACS → ⋮ →
**Custom repositories** → add the same address as category **Integration**,
install and restart. Without either, copy `custom_components/truma_inetx/` into
`config/custom_components/` and restart.

### Beta versions

**ESP32 Bluetooth proxy testers wanted.** Connecting through an ESPHome proxy is
still in beta testing. To take part:

- Run **3.8.1 or later**. From there on, the diagnostics download records why
  a connection dropped.
- Install **ESPHome 2026.12.0 or later** on your ESP32.
- [Report](https://github.com/darenshaw/truma-inet-x-ha/issues) how it goes, with
  the diagnostics download if the connection drops
  ([issue #28](https://github.com/darenshaw/truma-inet-x-ha/issues/28)).

Betas are marked as pre-releases on GitHub and are only offered if you ask for them:

1. **Settings → Devices & services → Marketplace** → the **Truma iNet X for HA**
   device → enable the **Pre-release** entity, then turn it on.
2. If a beta newer than your version is out, install it from **Settings → Updates**.
3. Restart Home Assistant.

On 2026.10 or older, in HACS: ⋮ → **Redownload** → **Show beta versions**, then
restart. To leave the beta, turn **Pre-release** off again; the next stable
release is then offered as usual.

### Switching from the original integration

This replaces [rpodgorny/hass-truma-inetx](https://github.com/rpodgorny/hass-truma-inetx).
Both use the internal name `truma_inetx`, so only one can be installed.

**Home Assistant 2026.11 or newer (Marketplace)**

1. Take a backup.
2. **Settings → Marketplace** → open the original → ⋮ → **Uninstall** →
   **Delete and uninstall**. This removes the Truma setup and its entities.
3. Restart Home Assistant.
4. **Marketplace → Add from link** → `darenshaw/truma-inet-x-ha`, then install
   it and restart.
5. [Pair](#pair) the panel again.

Do this within 30 days and entities should return with their old ids. Coming
from before 0.9.0b17, ids change: see [upgrading](docs/upgrading.md).

**2026.10 or older (HACS):** remove the original in HACS, keep the Truma entry
in Devices & Services, install this one and restart.

Since Home Assistant 2026.11, names on screen may include the device name first.
That comes from Home Assistant, not this integration, and entity ids are not
affected.

## Pair

> [!IMPORTANT]
> **Using an ESP32 proxy?** Turn off every other Bluetooth proxy, adapter and phone
> nearby before you pair: [the steps](#recommended-a-standalone-esp32-proxy).

The panel uses **Just Works** pairing and bonds only while its add-device
screen is up:

1. Put the panel **freshly** into add-device mode (Truma iNet X app, or at the
   panel).
2. Settings → Devices & Services: the panel should be discovered. Otherwise
   **+ Add Integration** → *Truma iNet X for HA*.
3. Press **Submit once**. Repeated submits make the panel need re-arming.

Usually done in seconds. If not — the panel stores only ~4 bonds and rejects
new ones when full: [pairing](docs/pairing.md).

## Supported hardware

The integration talks to whatever the iNet X panel reports on its bus, so the
list below is what has been seen, not a hard limit. Anything that has reported
shows up as its own device under the panel, named by the hardware (for example
*Combi 6 E* or *EBL25x 5*).

✅ measured or reported working on a real vehicle · 🟡 mapped from another project's testing, not yet
seen with this integration · 🔵 tested on the original integration this
build is based on · ⚪ same family and protocol, expected to work, no
report yet

**Panel software:** tested up to **3.6.18.1**, on an iNet X Panel with an Alde Compact
3020 HE and an iNet X Pro Panel with a Combi 4 (both panel hardware 3.4). A newer version
may work, but hasn't been tried. The Truma iNet X app and the diagnostics download show
which version your panel has.

### Heaters and boilers

| Hardware | Fuel | Status |
|---|---|---|
| **Alde Compact 3020 HE / 3020 Plus**, with an Alde 3020 or 3030 control panel | Gas + electric (1 / 2 / 3 kW) | ✅ the developer's own van (3030 Plus control panel) |
| **Truma Combi 4 / 6** | Gas | ✅ Combi 4  · ⚪ Combi 6 |
| **Truma Combi 4 E / 6 E** | Gas + electric (900 / 1800 W) | ✅ Combi 6 E (3.8, reported by a user)  · 🔵 Combi 4 E |
| **Truma Combi D 4 / D 6** | Diesel | 🔵 (Combi D 4 GEN2 measured) |
| **Truma Combi D 4 E / D 6 E** | Diesel + electric | ✅ Combi D 6 E (3.8, reported by a user) · 🔵 Combi D 4 E |

### Air conditioning

| Hardware | Status |
|---|---|
| **Dometic FreshJet 2200** (roof unit) | ✅  |
| **Truma Aventa Compact Plus** 2nd gen | 🟡 dehumidifying and ambient light,  |
| Other Truma Aventa models | ⚪ |

### Power units, tanks and gas

| Hardware | Status |
|---|---|
| **Schaudt EBL** electrical block | ✅  |
| **Nordelettronica NE315** Gen2 | 🟡 leisure battery, D+, 12 V supply, |
| **Truma LevelControl** gas bottle sensors | ✅ two bottles, named per bottle |
| Fresh and grey water tank sensors | ⚪ mapped, no report yet |
| Van lights, inside and outside | ⚪ mapped from a Nordelettronica NE315 Gen2, switching not tried yet |

**Lights and the water pump depend on your panel.** Truma says: "On-board electronics
are only integrated in the iNet X Pro Panel"
([Truma](https://camp.truma.com/en/inetx/)). The standard panel's menu can list these
switches too, but that doesn't mean they will work. This integration shows them on any
panel that reports them.

Have something not listed, or marked ⚪? Please [open an issue](https://github.com/darenshaw/truma-inet-x-ha/issues)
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

Have hardware this build does not know yet? Every value the panel reports that
has no entity of its own gets a hidden **raw sensor** on the device that sent
it. Enable them to see what your panel is saying: see
[raw values](docs/entities.md#raw-values-for-hardware-this-does-not-know).

From 3.10.0b1 your phone can tell you when fresh water runs low or grey water is getting
full: see [tank level alerts](docs/entities.md#tank-level-alerts).

Entity names, setup screens, repairs and phone alerts are in English, German and, from
3.10.0b1, French and Dutch. They follow your Home Assistant language. The dashboard cards
are in English.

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

Please [open an issue](https://github.com/darenshaw/Truma-INET-X-HA/issues/new/choose)
and pick the form that fits:

- **Something isn't working:** a wrong reading, a control that does nothing,
  dropped connections, or hardware that isn't supported yet. You'll need your
  diagnostics file.
- **Can't find or pair the panel:** try the [pairing guide](docs/pairing.md)
  first. No diagnostics file needed.

**To get the diagnostics file:** Settings → Devices & services → Truma iNet X for
HA → open the device → ⋮ → **Download diagnostics**, ideally while the problem is
happening and before Home Assistant restarts. It includes the last 30 connects,
drops and failed attempts, so for a dropped connection it is usually all that
is needed.

Issues are public. Bluetooth addresses are removed from the file, and from 3.8.2
serial numbers are too. For a security problem, please follow the
[security policy](SECURITY.md) instead.

The file holds everything the panel reports, and what it says each value means:
see [diagnostics](docs/diagnostics.md). It can be read back offline with
`tools/dump_bus.py`.

Reconnects can still wedge for minutes and clear by themselves; that and the
rest are in [known limitations](docs/limitations.md).

## Docs

- [Alde Compact 3020](docs/alde-3020.md) — every entity on an Alde setup, and setting the temperature
- [Upgrading](docs/upgrading.md) — the Combi gas switch in 3.8, the 0.8.x entity rename, and what to do
- [Reaching the panel](docs/connectivity.md) — RPA, kernels, proxies, addresses
- [Pairing](docs/pairing.md) — the finicky bits, and where a bond lives
- [Entities](docs/entities.md) — every entity (Truma Combi included), and what the panel withholds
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

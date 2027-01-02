# Changelog

Changes to **Truma iNet X for HA** (formerly the Alde Compact 3020 build of the
Truma iNet X integration), for Truma Combi and Alde boilers.
Versions follow `manifest.json`. Up to 0.9.0b25+alde3020.7 they were
`<upstream>+alde3020.<n>`; from 3.4.0 the build has its own version number.

## 3.10.0b1 — 2027-01-04 (beta)

Tested offline only, not yet on a van.

### Added
- **Tank level alert.** A message on your phone when fresh water runs low or grey water is
  getting full, at a level you choose for each. Off until you pick a phone under
  **Configure**, where it shows once your panel has reported a tank level.
- **French and Dutch**, for entity names, setup screens, repairs and phone alerts. They
  follow your Home Assistant language. Existing entity ids don't change. The dashboard
  cards stay in English.

### Changed
- **The connection history is kept after a restart**, and so are the Last disconnect
  sensors. The diagnostics download now has the last 50 events instead of 30, and marks
  each restart.

### Fixed
- **A tank sensor that stops answering is asked again every 10 minutes.** Before, its level
  could stay on the old reading until Home Assistant restarted.

## 3.9.0 — 2027-01-02

Everything from the 3.9.0 betas below.

Panel software tested up to: **3.6.18.1** (with 3.9.0b4).

**Van light switches are still in beta testing**, and so is using an ESP32 Bluetooth
proxy. **If an ESP32 is powered from your light circuit, turning the lights off may turn
it off too.** If it's your Bluetooth proxy, you won't be able to turn the lights back on
from Home Assistant.

### Added
- Phone alert when Truma goes offline, and when it's back. Off until you pick a phone
  under **Configure**.
- Warning when heating or hot water is on but no heat source is.
- **Off** in the heat source list on an Alde.
- A check of your Home Assistant, ESPHome and Bluetooth setup, with a repair if something
  needs attention.
- Where your van reports them: internal and external light switches (beta), solar charging
  current, leisure battery type and grey water heating status.
- A panel timeline and setup record in the diagnostics download.

### Changed
- Changing a setting no longer drops the Truma connection.
- Home Assistant 2025.3 is now the oldest supported version.

### Fixed
- Leisure battery current read ten times too high. Older readings in your history aren't
  corrected, so graphs will show a step. If you use this reading in a helper or
  automation, check it after updating.
- No more request to pair again when the Bluetooth proxy is offline.
- The panel's device page now shows its current software version.
- Demo mode, a showroom setting, is now hidden by default. If you already have the sensor it
  stays, and you can turn it off in its settings.

### Known issue
- If the integration reloads while Truma is offline, the phone alert may be sent twice, or
  the "back" message may be missed.

## 3.9.0b6 — 2026-12-31 (beta)

Panel software tested up to: **3.6.18.1** (with 3.9.0b4).

### Fixed
- **Leisure battery current and Solar charging current read ten times too high.** Both
  now show the right number of amps. If you correct them yourself with a helper or template,
  remove it after updating.

## 3.9.0b5 — 2026-12-31 (beta)

Panel software tested up to: **3.6.18.1** (with 3.9.0b4).

### Fixed
- **The panel's software and hardware versions on its device page are now its own.** The
  page could keep showing the version from before a panel update. It now follows the
  panel, and other devices that report a version show theirs too.

## 3.9.0b4 — 2026-12-30 (beta)

Panel software tested up to: **3.6.18.1** (with 3.9.0b3).

### Added
- **A panel timeline in the diagnostics download** (`panel_timeline`): when the panel's
  software and error catalogue changed, which values are new since, faults coming and
  going, and the panel's local time against UTC. It survives a restart, so a problem can
  be matched to a panel update. No serial numbers or names are kept.

### Fixed
- **No more request to pair again when the Bluetooth proxy is offline.** With the ESP32
  off the Wi-Fi, Home Assistant still counted the panel as in range and asked for a new
  pairing. A repair now says the proxy is offline and what to check, and goes away when
  the panel reconnects.

## 3.9.0b3 — 2026-12-30 (beta)

Lights, solar charging and battery type for vans whose electrics are connected to the
iNet X panel.

### Added
- **Internal lights** and **External lights** switches, on vans whose electrical block
  reports them. Truma says on-board electronics need an iNet X Pro Panel. Tested offline
  only: not yet tried on a van.
- **Grey water heating**, a read-only on/off sensor for what looks like the grey water
  tank's frost protection.
- **Solar charging current** and **Leisure battery type**, where the electrical block
  reports them. The solar figure has not been checked against a real charge yet.

## 3.9.0b2 — 2026-12-27 (beta)

3.9.0b1 with the privacy change from 3.8.2 and two small additions. Tested offline only.

### Added
- **Off** in the thermostat's heat source presets on an Alde, and so in the basic card's
  Heat source list. It switches gas and electric both off, so nothing heats until you pick
  a source again. With both off the preset now reads *Off* instead of being empty.
- The connection record in the diagnostics download names a session that was restarted on
  a Bluetooth link that stayed up (`session_restarted`), with the reason. Before, it only
  showed as one connect counted twice.

### Changed
- The diagnostics download no longer contains serial numbers, the panel's unique ID or its
  certificate fingerprint. See 3.8.2 below.

## 3.9.0b1 — 2026-12-27 (beta)

Everything in 3.8.1, plus a check of what the panel needs, a phone alert, a heat source
warning, and settings changes that no longer drop the connection. Tested offline only.

### Added
- **Phone alert when Truma goes offline.** Under the integration's **Configure**, tick the
  phones to tell and how long it must be offline first (10 minutes to begin with). You get
  one message then, and one when it is back. Off until you tick a phone.
- **Warning when no heat source is on.** With heating or hot water on and gas, diesel and
  electric all off, nothing heats. The basic card now says so, and a **No heat source
  selected** sensor on the heater can be used in automations.
- **A minimum requirements check.** It looks at the Home Assistant version, the ESPHome
  version of each Bluetooth proxy (2026.12.0 or later), whether anything here can connect
  to the panel at all, and whether a local Bluetooth adapter is on its own on Linux kernel
  6.19 or later. Adding a panel shows a warning before pairing, and you can always carry on.
  After that it checks every hour and raises a repair, which clears itself once fixed.
- **Choices for an old proxy**, on its repair: start the update where Home Assistant offers
  it, see the steps, turn the proxy off and use this computer's Bluetooth where that could
  work, or carry on. Nothing is updated or turned off without a second confirmation.
- **The result is kept for the diagnostics download**: the first check and each change
  since, with the versions, which adapter carried the panel, when it was last connected
  and how many times it dropped on each setup. Unlike the connection record it survives a
  restart. Bluetooth addresses are left out.

### Changed
- **Changing a setting keeps Truma connected.** Options that reload the integration,
  switching an entity on, and **Reload** used to close the Bluetooth connection and make a
  new one, which some panels refuse until they are power-cycled. The connection now carries
  on through it. Pairing again, disabling the integration and restarting Home Assistant
  still close it.
- **Home Assistant 2025.3 is the oldest supported version.** HACS was told 2024.12, but the
  entities have needed 2025.3 for some time and fail to load before it.

## 3.8.2 — 2026-12-27

3.8.1 with one privacy change, and nothing else.

### Changed
- The diagnostics download no longer contains the serial numbers of your panel and
  appliances, or the panel's unique ID and certificate fingerprint. These files are often
  posted in public. Labels such as "LC-Rechts" on gas bottle sensors stay, and the serial
  numbers are still on each device's page in Home Assistant.

A file downloaded with an older version still contains them, so please don't post one of
those in public without removing them first.

## 3.8.1 — 2026-12-27

Everything from the 3.8.1 betas below. It makes connection problems easier to recover
from and to diagnose.

Tested on an Alde Compact 3020 HE, through a USB Bluetooth adapter and through an ESP32
proxy with the `on_boot:` code. On the proxy the connection still dropped briefly a few
times overnight, and came back by itself in about 45 seconds each time. A Combi 4 user
also reports about 31 hours without noticing a lost connection, through an ESP32 that
doesn't have that code yet. The session restart below has not been needed on our own
hardware yet, so here it is covered by offline tests only.

**Using an ESP32 proxy is still in beta testing.** Updating the integration is not enough
on its own: the proxy needs the
[`on_boot:` code](README.md#recommended-a-standalone-esp32-proxy), then a fresh pairing.

**Alde heaters also need an Alde 3020 or 3030 control panel**, alongside the Truma iNet X
panel.

### Added
- Diagnostic sensors on the panel: Last disconnect, Last disconnect reason, Failed
  connects in a row, Connected via, and Signal strength (off by default).
- A connection record in the diagnostics download: the last 30 connects, drops and failed
  attempts with reasons, plus details of each ESPHome proxy and what is using its
  connections.
- A plain-words repair card when connects keep failing with the panel in range.

### Changed
- A session that stalls is restarted without closing the Bluetooth link, because closing
  it can make the panel refuse new connections.
- A failed pairing says when the Bluetooth proxy has no free connection.
- The log says who closed the link: this integration, or something outside it.

### Fixed
- No empty Outside temperature sensor on a panel with no outdoor sensor wired to it.

### Documentation
- [Connectivity](docs/connectivity.md): a standalone ESP32 proxy with full code, which
  equipment to use, and ESPHome 2026.12.0 or later.
- The README and [Alde page](docs/alde-3020.md) say which Alde control panel is needed.
## 3.8.1b6 — 2026-12-26 (beta)

Everything in 3.8.1b5, plus one fix. Tested offline only.

### Fixed
- **An empty Outside temperature sensor on the panel.** With **Only create entities for
  detected hardware** turned off, the panel got an Outside temperature that always read
  unknown where no outdoor sensor is wired to it, such as with an Alde. It is no longer
  created there, and one left by an earlier version is removed. The Alde's own Outside
  sensor, and a panel sensor that is fitted, are unchanged.

## 3.8.1b5 — 2026-12-26 (beta)

Everything in 3.8.1b4, plus more in the diagnostics download. Tested offline only.

### Added
- **More in the diagnostics download**, so less has to be asked for in an issue
  ([issue 28](https://github.com/darenshaw/truma-inet-x-ha/issues/28)): each ESPHome
  proxy's version, whether it is online and its uptime, Wi-Fi signal, free memory and
  last reset reason where it reports them; what is holding each Bluetooth connection
  (the panel, or which integration); every adapter that hears the panel; how long each
  connection lasted; and the panel's and heater's firmware. Bluetooth addresses, IP
  addresses and Wi-Fi names are left out.

## 3.8.1b4 — 2026-12-25 (beta)

Everything in 3.8.1b3, with its connection record corrected. Tested offline only.
Not published: its changes are in 3.8.1b5.

### Fixed
- **Connected via named the wrong adapter.** It showed whichever adapter or proxy heard
  the panel best, not the one carrying the connection, so a panel connected through a USB
  adapter could read as connected through a proxy. The sensor, the signal strength and the
  connection record in the diagnostics now describe the adapter in use. In a diagnostics
  file from 3.8.1b3, go by `transport` (`proxy` or `local`) instead.

## 3.8.1b3 — 2026-12-24 (beta)

Everything in 3.8.1b2, plus easier diagnosis of connection problems, prompted by
[issue 28](https://github.com/darenshaw/truma-inet-x-ha/issues/28). Tested offline only.

### Added
- **A record of the connection** is kept whether or not debug logging is on: the last
  30 connects, drops and failed attempts, with the reason, which adapter or proxy was
  used, the signal strength, and how many Bluetooth connections each proxy had in use
  when a connect failed. It is in the diagnostics download, along with the
  integration version.
- **Diagnostic sensors** on the panel: Last disconnect, Last disconnect reason,
  Failed connects in a row, Connected via, and Signal strength (off by default). They
  stay readable while the panel is disconnected.
- **A plain-words repair card** beside Home Assistant's "Authentication expired"
  re-pair card, when connects keep failing with the panel in range. It says which
  adapter or proxy hears the panel, how strongly, how many connections are in use and
  whether any is full, and what to do. It clears itself on the next good connect.

### Changed
- The problem and pairing report forms ask for the diagnostics file first, say exactly
  where to read the integration version, and ask for the proxy's connection count and
  any other Bluetooth integrations sharing it.
- Both forms can't be sent without the ESPHome version on the proxy ("no proxy" if
  there isn't one), the connection count, other Bluetooth integrations, the panel's
  signal strength, the heater model, and whether the Truma phone app was open nearby.
  The pairing form also asks whether the proxy was restarted, and the problem form
  asks when it happened.
- The forms say where to find the version in Marketplace (Home Assistant 2026.11 and
  later), and the README says how to get beta versions from Marketplace.

### Documentation
- [Diagnostics](docs/diagnostics.md): the connection record.
- [Connectivity](docs/connectivity.md) and [entities](docs/entities.md): the new card
  and sensors.

## 3.8.1b2 — 2026-12-24 (beta)

Everything in 3.8.1b1, plus a clearer message when pairing fails because the
Bluetooth proxy is full ([issue 28](https://github.com/darenshaw/truma-inet-x-ha/issues/28)).
Tested offline only.

### Changed
- **A failed pairing says when the proxy has no free connection.** An ESPHome proxy
  holds only a few connections, shared with other integrations such as battery
  monitors. When every one is taken, pairing now shows "no free connection" with how
  many are in use, instead of the general pairing error.
- After any failed pairing, the log lists each adapter or proxy's connections in use
  and which devices hold them.

### Documentation
- [Connectivity](docs/connectivity.md): proxy connection slots, and what to do when
  they are full.

## 3.8.1b1 — 2026-12-24 (beta)

Tested offline only here. The change comes from
[PR 60](https://github.com/rpodgorny/hass-truma-inetx/pull/60) by Seppl01 in the original
project, who reports it recovering three times out of three on a Combi 4 over an ESPHome
proxy.

### Changed
- **A session that stalls is restarted without closing the Bluetooth link.** Closing it
  can make the panel refuse new connections until it is power-cycled. The restart is
  tried twice, then the link is closed and reconnected as before. Poll mode is unchanged.
- The log says who closed the link: `closing the BLE link (…)` with the reason when this
  integration did, `the BLE link was closed from outside` when it was the proxy, the panel
  or the radio.
- Commands are refused, with "not connected", until a restarted session is registered.

### Documentation
- [Connectivity](docs/connectivity.md): use ESPHome 2026.11.0 or later on a Bluetooth
  proxy. 2026.10 can lose the pairing.

## 3.8.0 — 2026-12-23

Everything from the four 3.8.0 betas below. On an Alde Compact 3020 HE the presets
and the basic card were used with the real heater. A Combi 6 E user reports the
beta working. A user paired a panel fresh through an ESPHome Bluetooth proxy (an
ESP32 NodeMCU WROOM-32) and reports everything working. Clearing an old pairing on a
proxy is covered by offline tests only.

**Upgrading on a Combi:** gas is now a switch, so dashboards and automations that use
`binary_sensor.<heater>_gas` need pointing at `switch.<heater>_gas`. See
[upgrading](docs/upgrading.md).

### Added
- Heat source presets on the Alde thermostat (gas, electric 1/2/3 kW, or both), and a
  **Heat source** list for them on the basic card.
- Gas on/off switch on a Combi, which timers can use too.
- Outside temperature for a sensor wired to the panel, as a Combi can have.
- An option to clear an old pairing saved on ESPHome Bluetooth proxies, offered after a
  failed pairing.

### Fixed
- No more false "did not apply" errors when the panel is slow to apply a command.
- Pairing: Reconfigure pauses the running connection, one refused attempt no longer
  uses up the whole pairing time, and the "discovered" card follows the panel's changing
  Bluetooth address.
- Basic card: the power button also switches heating on, and there is no fan button on
  a heater without a fan mode.

## 3.8.0b4 — 2026-12-22 (beta)

### Fixed
- **Basic card: the power button also switches heating on.** It only switched it
  off, so with the heater off it did nothing. It is no longer lit while the heater is
  off.
- **Basic card: no fan button on a heater without a fan mode**, such as an Alde. Home
  Assistant refused the command.
- A heating on/off command that the panel holds is now noted in the log and counted in
  the diagnostics, like other held commands.

## 3.8.0b3 — 2026-12-22 (beta)

Ported or adapted from the original integration. Not yet tried on real hardware
here; covered by offline tests only.

### Fixed
- **No more false "did not apply" errors.** The panel can hold a command for up to
  about 13 minutes and then apply it. That was reported as a failure after 15
  seconds and dropped the connection. Now it is noted in the log and counted in the
  diagnostics, and the entity follows when the panel applies it. This replaces the
  check added in 3.6.3. See [limitations](docs/limitations.md).
- **Reconfigure pauses the running connection** while it pairs, and starts it again
  if pairing fails. The two used to compete for the panel.
- **One refused pairing no longer uses up the whole attempt.** The panel's next
  address gets its turn, and a refusing address is not asked again for 20 seconds.
- **The "discovered" card follows the panel's changing Bluetooth address** instead
  of pointing at an old one.

### Added
- **Clear the old pairing saved on Bluetooth proxies**: an option on the pairing
  step, shown after a failed attempt, for ESPHome proxies. Off unless ticked. From an
  open pull request on the original integration. See [pairing](docs/pairing.md).
- **Outside temperature** for a sensor wired to the panel, as a Combi can have. It
  appears only where the panel says one is fitted.

### Changed
- Choosing a hot water step while hot water is off sends the step only once the panel
  has applied the switch-on. If that takes over 5 seconds, a message asks you to
  choose it again.

## 3.8.0b2 — 2026-12-22 (beta)

Not yet tried on a real Combi; covered by offline tests only.

### Changed
- **Gas is a switch on a Combi** (`switch.<heater>_gas`), as it already was on an
  Alde. It was a read-only sensor because the heater had been seen turning gas on
  by itself. Later measurements on a Combi 6 E showed it only does that when gas is
  the last source left and heat is still needed. Ported from
  [the original integration](https://github.com/rpodgorny/hass-truma-inetx/commit/61aa226).
  The old `binary_sensor.<heater>_gas` stays as unavailable until you delete it: see
  [upgrading](docs/upgrading.md).
- **Timers can switch gas on a Combi.** Timers saved before this update leave gas as
  it is until you set **Gas on** in them.
- A timer that turns gas off now sets the electric level first, so the heater is
  never left without a source in between.

## 3.8.0b1 — 2026-12-22 (beta)

A beta while the presets are tried on a real Alde. So far they are covered by
offline tests only.

### Added
- **Heat source presets on the Alde thermostat**: gas, electric 1/2/3 kW, or gas
  plus electric 1/2/3 kW, set together in one choice. The separate gas switch and
  electric select stay. A Combi gets none, because its heater moves the gas source
  itself.
- **Heat source list on the basic card** (Truma climate dial), for those presets.
  The custom card is unchanged.

### Changed
- The basic card's URL now carries the file's modification time, as the other two
  cards' already did, so an edit reaches the browser without a version bump.

### Docs
- README: how to switch from the original integration, and install steps for the
  Marketplace that replaced HACS in Home Assistant 2026.11.
- README: choosing Bluetooth hardware, with links to Home Assistant's adapter lists.

## 3.7.2 — 2026-12-21

Wording only; nothing changes in the integration.

### Docs
- The Alde boilers are now named **Alde Compact 3020 / 3020 Plus** throughout
  the README (was 3020 / 3030 in places, and "standard and plus" in one).
  The Alde **3030 Plus control panel** in the developer's van is unchanged:
  that is the panel, not the boiler.
- README banner and social preview image redrawn with the new name.

## 3.7.1 — 2026-12-19

Security update for cbor2, plus four improvements taken from
[WomoNET/ha-truma-inetx](https://github.com/WomoNET/ha-truma-inetx), whose
command sequences were verified on a Combi 6. None changes anything on an
Alde.

### Security
- cbor2 updated from 5.6.5 to 5.9.0, which fixes three published
  vulnerabilities in the library: GHSA-3c37-wwvx-h642 and GHSA-9q9c-vjxh-p795
  (denial of service from crafted CBOR data) and GHSA-wcj4-jw5j-44wh (decoder
  reuse leaking shared values). The integration only calls `cbor2.dumps` and
  `cbor2.loads` on small messages. 5.9.0 encodes those messages to the same
  bytes as 5.6.5, so nothing changes for the boiler.

### Changed
- Docs use the integration's current name, **Truma iNet X for HA**, in place of
  *Truma iNet X (Alde 3020)*, and say plainly that it works with Truma Combi
  boilers as well as the Alde Compact 3020 / 3030.
- README: timers marked as beta, development hardware corrected to an Alde
  3030 Plus control panel with an Alde Compact 3020 HE boiler, and the upstream
  note now refers to Truma Combi setups.
- Timers card description no longer names only the Alde.

### Fixed
- **Combi ventilation.** Choosing fan only now sets the mode and then
  switches air circulation on, so a fan level set afterwards is no longer
  ignored. Leaving fan only switches air circulation off first, which is what
  ends ventilation on the panel. Only on an appliance that publishes
  `AirCirculation.Active`.
- **Combi hot water.** Picking a temperature with hot water off switches it
  on, waits for the heater to report ready, and only then sends the step; a
  step sent earlier left the heater stuck in ready. A heater that answers
  "ready" (idle) to being switched on is no longer taken for a discarded
  write, which used to end the session. Hot water already on is not switched
  on again.

### Added
- **Pair again prompt.** If connecting fails 8 times in a row while the panel
  is advertising, Home Assistant shows a re-pair card for the panel (the
  panel keeps about four pairings and drops the oldest when a phone is
  added). It runs the same pairing step as setup.
- **Faster return.** When the panel is heard again after a minute or more of
  silence, the integration reconnects at once instead of waiting out the
  retry delay.

## 3.7.0 — 2026-12-15

### Added
- **Raw sensors for parameters nothing else presents.** Every bus parameter
  without an entity of its own gets a diagnostic sensor, disabled by default,
  on the device that sent it — named after the parameter, e.g.
  *VBat.State (raw)*. Numbers stay numbers, structures show as compact JSON
  with the structure in the `value` attribute, and the attributes carry the
  topic, parameter, bus address and the device's own description. Read-only.
  Housekeeping topics, the climate entity's own values, timer slots and
  commands are left out. Meant for owners of hardware this build has not
  seen: enable them to see what the panel reports. See
  [entities](docs/entities.md#raw-values-for-hardware-this-does-not-know).

### Changed
- The integration's name in Home Assistant is now **Truma iNet X for HA**,
  matching HACS.

## 3.6.6 — 2026-12-15

### Changed
- Repository renamed from `truma-inet-x-to-alde-3020` to `truma-inet-x-ha`.
  All links (manifest documentation and issue tracker, README, HACS button,
  dashboard cards, repair issue) point at the new name. The integration
  domain is unchanged, so existing installs are not affected.
- HACS display name is now **Truma iNet X for HA**.

### Docs
- README banner at the top, and a social preview image.
- README typo fixed.

## 3.6.5 — 2026-12-15

### Changed
- Placeholder devices use plain hardware names: **Truma Combi**, **Power
  unit**, **Air conditioner**, **Water tanks**, **Gas bottles** and **Other**,
  without "(not fitted)" / "(not reported)". Their model starts
  "Placeholder:" so the device page still says what they are. Entity ids do
  not change.

### Docs
- README: a **Supported hardware** section listing heaters and boilers (Alde
  Compact 3020 HE / 3030, Truma Combi gas, E, D and D E), air conditioners,
  power units, tanks and gas sensors, each marked measured, mapped, tested
  on the original integration (Combi D and E variants) or expected.

## 3.6.4 — 2026-12-15

### Added
- Rows for hardware this build has not seen itself, taken from Moormerlander's
  ESPHome build of the same panel (esphome-truma-inetx), where testers checked
  them. On a vehicle without that hardware they appear only as placeholder
  stand-ins, with "Only create entities for detected hardware" off.
  - Power distribution unit (e.g. Nordelettronica NE315 Gen2): **Leisure
    battery charge**, **Leisure battery current** (+ = charging),
    **Leisure battery capacity**, **Engine running (D+)**, **12 V supply**,
    **12 V main switch**, **Switch outputs active**.
  - Combi and roof units: **Air circulation** (running).
  - Truma Aventa Compact Plus 2nd gen: **Dehumidifying**, **Ambient light**
    switch and **Ambient light brightness**.
- The Combi E energy source (diesel/gas and 900/1800 W) was already mapped.

### Changed
- The single **Not detected** device is split into placeholder devices named
  by the hardware they stand in for: **Truma Combi (not fitted)**, **Power
  unit (not fitted)** (Nordelettronica NE315, Schaudt EBL…), **Air
  conditioner (not fitted)**, **Water tanks (not fitted)**, **Gas bottles (not
  fitted)** and **Other (not reported)**. The old device becomes "Other (not
  reported)"; entity ids do not change. With the hardware fitted, entities are
  built on the real device, named by the hardware, as before.

### Fixed
- A placeholder for a panel timer parameter stays on **Other (not reported)**
  instead of joining **Timers (iNet X)**.

## 3.6.3 — 2026-12-15

### Added
- **Timer schedule 1–6**: a sensor for each filled panel timer slot showing
  what it holds in one line, e.g. "23 °C: 06:30, daily" or
  "07:00-07:30, Mon Tue Wed Thu Fri". The name, start, end and days are also
  attributes. The timer itself stays read-only over BLE; it is still set up on
  the panel and armed with its **Timer N** switch.
- **Active timers**: how many panel timer slots are armed
  (`TimerConfig.TimerEnableCount`), where the panel publishes it.
- A **Timers (iNet X)** device below the panel, beside **Timers (HA)**. The
  panel's **Timer 1–6** switches move onto it, with the new schedules and the
  active count. Entity ids, history, dashboards and automations are
  unchanged: only the device they are listed under moves.
- Idea from Moormerlander's ESPHome build of this panel
  (esphome-truma-inetx), which reads the same parameters.

## 3.6.2 — 2026-12-15

### Fixed
- Ready for Home Assistant 2027. The device registry calls that HA 2026.12
  reports as deprecated are replaced, so nothing breaks in 2027.8 or 2027.12:
  - devices are linked to the panel when their device info is built, rather
    than by setting `via_device_id` on it like a dict;
  - device info is read and unpacked through `as_dict()` rather than
    `.get()` or `**`;
  - devices are looked up with `async_get_device_by_identifier` rather than
    `async_get_device`.
- Older Home Assistant versions keep working: each change falls back to the
  old call where the new one does not exist.
- No change to devices, entity ids, history, automations or dashboards.

## 3.6.1 — 2026-12-15

### Fixed
- Timers card: the **All timers** switch sits on the right of its label, like
  each timer's switch. In 3.6.0 the form's label style stacked it, centred,
  under the words.

### Changed
- The timers card screenshot shows the sliding switches and the **All
  timers** row.

## 3.6.0 — 2026-12-14

### Added
- **Home Assistant timers** for the Alde: up to ten, each with a start and end
  time, days of the week, heating / hot water / both, temperature, energy
  priority (Electric or Gas), electric level and gas on/off. They live in Home
  Assistant because the panel's own timers are read-only over BLE.
- A timer sends its settings **once at the start** and switches off **at the
  end** only what it still owns. It never re-sends in between, so the Alde's
  load monitor and changes made by hand are left alone.
- Overlaps over the same function (heating/heating, water/water, or "both"
  against either) are flagged; the later start takes priority once confirmed.
  Heating against water is no overlap.
- After a restart nothing is re-sent; timers already running still switch off
  at their end.
- A heating timer ending leaves hot water on that another timer (or a hand)
  had on: on an Alde, room climate off switches the hot water off with it, so
  the timer puts it back.
- New **Truma timers card** (`custom:truma-timers-card`): edit in place,
  sliding on/off switch per timer, add, delete with a confirmation, overlap
  warning in red.
- A **Timers (HA)** device below the panel, holding one switch per timer
  (`Timer <name>`) and the **All Home Assistant timers** master switch. The
  panel keeps only its own **Timer 1–6** slot switches, so the two kinds of
  timer never share a device.
- **All Home Assistant timers**, also on the card as **All timers**: off ends
  anything running and starts nothing; each timer keeps its own on/off, so
  back on brings back exactly the timers that were on, each at its next start.
  The choice survives a restart. Useful in an automation (away, storage, or
  your own frost guard).
- **Set timer** (`truma_inetx.set_timer`) and **Delete timer**
  (`truma_inetx.delete_timer`) actions, so scripts, automations and voice can
  manage the timers without the card. Set timer adds a timer, or changes one
  named in `timer` (by name or id); only the fields given change, and a new
  timer starts from the card's defaults. An overlap is refused unless
  `allow_overlap` is set. Both return the timer as a response.

### Fixed
- CI: the test stubs, the brand folder (only the icons Home Assistant uses)
  and the manifest keys' order.

### Upgrading from the 3.6.0 betas
- Nothing to do: timers, switches and entity IDs carry over. The HA timer
  switches move from the panel device to **Timers (HA)** by themselves.

## 3.5.0 — 2026-12-11

### Added
- Custom card: **interaction options** for the extra buttons — `tap_action`,
  `hold_action` and `double_tap_action` using Home Assistant's standard
  actions, card-wide (visual editor) or per button.
- Custom card: **icon position** (`icon_position`: top / left / right /
  bottom) and **content alignment** (`content_align`: left / center / right),
  card-wide or per button.

- Custom card: optional **settings (cog) button** in the header with its own
  tap / hold / double tap actions, and a **picture / icon slot** in the
  opposite corner. The picture can be picked from the **Media** folder (or
  uploaded) and can be **oblong** (a 2:1 wide rectangle) as well as rounded,
  circle or square, with an exact width / height if wanted. The header text
  can be hidden (`hide_name`).

### Changed
- Custom card: button rows take up to **four** buttons each (was three).
- Custom card: a long press on a phone no longer fires the hold action twice
  (timer and contextmenu).
- **Climate uses Home Assistant's new temperature names**
  (`native_current_temperature` / `native_target_temperature`). Home
  Assistant 2026.11 deprecated the old ones and drops them in 2027.11, which
  would have left the heating with no reading or setpoint. Older Home
  Assistant versions still work. (Ported from upstream 0.10.0b1.)

### Fixed (ported from upstream rpodgorny/hass-truma-inetx)
- **Writes the panel accepts but ignores now show as failures.** A change
  (setpoint, mode, switch) only counts as done once the heater reports the new
  value. If it does not within 15 s, the error is shown in Home Assistant and
  the connection is restarted, which is what gets writes working again.
  Fault-reset requests are sent without waiting. (Upstream 0.10.0b3.)
- **A connection that hangs is retried.** Connecting and subscribing now has a
  90 s limit; before, a link that came up but never delivered data could leave
  every entity unavailable for good with nothing in the log. (Upstream
  0.9.0b48.)
- **Modes come back when the panel allows them again.** Options the panel
  marked unavailable (e.g. while off hook-up) stayed hidden until the
  integration was reloaded. (Upstream #34, 0.9.0b26.)

## 3.4.0 — 2026-11-30

### Added
- **Temperature offset** (number, on the panel, disabled by default): a
  correction to the panel's room temperature, −5.0 to +5.0 °C in 0.1 °C
  steps. The panel publishes it as not available on an Alde 3020, so it may
  have no effect there; check the room temperature after changing it.
- Number entities can now be scaled from the wire (tenths of a degree here).

### Removed
- The read-only **Timer *n* schedule** and **Timers enabled** sensors. The
  **Timer *n*** on/off switches stay; timers are still set up at the panel.
  The "Only create entities for detected hardware" option still creates the
  switches for empty timer slots when off.

## 0.9.0b25+alde3020.7 — 2026-11-26

### Added
- **"Only create entities for detected hardware"** option (Settings → Devices
  & services → Truma iNet X → Configure). It is on by default, which keeps the
  existing behaviour. When off, every entity the integration can map is
  created:
  - parameters no device on your bus publishes go on a **Not detected**
    device. They are always unavailable, so you can hide or disable the
    ones you don't want;
  - timer slots the panel marks as empty are created too;
  - if that hardware turns up later, its real entity is created on its own
    device and the placeholder is removed.
  Changing the option reloads the integration. Turning it back on removes the
  Not detected device, its entities and the empty timer slots.

### Fixed
- **Entities no longer vanish when the panel is out of range at startup.**
  Entities are built from what the panel has published, and the bus started
  empty on every Home Assistant start, so a restart with the vehicle switched
  off or out of Bluetooth range created no entities at all and dashboards
  showed "entity not found". The coordinator now saves the last known bus
  (devices, parameters and descriptions) in its existing storage file, once
  discovery finishes and at most once a minute after that. It restores the
  bus at startup, so every entity is created straight away and stays
  *unavailable* until a live session replaces the stored values.

## 0.9.0b25+alde3020.6 — 2026-11-01

### Added
- **Custom dashboard card** `custom:truma-climate-dial-custom-card`
  (*Truma climate dial (custom)* in the card picker). It extends the bundled
  thermostat dial with:
  - a round power button (off ↔ heat) that lights while heating is on;
  - an optional HVAC mode row showing only the modes the entity reports;
  - up to two rows of up to three buttons for switches, selects and buttons,
    sharing the row width equally (tap to toggle, pick or press; long-press
    for more-info);
  - colour, border, opacity and text-size options in the visual editor,
    overridable per button.
  See [docs/card.md](docs/card.md#custom-card-dial-plus-buttons).

### Changed
- `__init__.py` now serves and registers
  `frontend/truma-climate-dial-custom-card.js` alongside the base card. The
  card's URL is cache-busted with the integration version plus the file's
  modification time.
- README and `docs/card.md` document the new card. The README summary at the top
  now lists both dashboard cards.
- Links now point to this repository instead of upstream: `codeowners`
  (`@darenshaw`), the "Learn more" link on the can't-reach-panel repair issue,
  the base card's documentation link, and the README CI badge. README now asks
  for all issues with this build to be reported here. The credit to upstream
  (rpodgorny/hass-truma-inetx) stays, as GPL-3.0 requires.

## 0.9.0b25+alde3020.5 and earlier

See the git history. The Alde Compact 3020 changes up to this point are
documented in [docs/alde-3020.md](docs/alde-3020.md).

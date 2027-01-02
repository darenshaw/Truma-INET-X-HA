# Diagnostics

[← README](../README.md)

The device page's ⋮ → **Download diagnostics** dumps the config entry, whether
the last update succeeded, and the whole bus — every address the integration has
heard from, in hex, with everything that address published under it. That is the
evidence for what is on a given vehicle's bus, and the form addresses are read
and quoted in.

Each device also carries its own `param_meta`: what it says each parameter *is*,
as opposed to what it currently reads — its range, whether it can be written,
and for an enum the panel's own name for every value, with the ones this vehicle
cannot produce marked. Truma documents none of the protocol, but the panel
describes it in every frame, so a download answers "what does this value mean"
without anyone watching their heater and writing it down. The same descriptions
are logged, once each, at debug level.

## The connection record

From 3.8.1b3 the download also carries `connection_history`: the last 50
(30 before 3.10.0b1) connects, drops and failed attempts, recorded whether or not debug logging was
on (issue #28). Each entry has the time in UTC and, as it applies:

- **connected:** which adapter or proxy carried the link (`via`), the
  transport (`proxy` or `local`), the address kind and that adapter's signal strength.
  In 3.8.1b3 `via` and the signal were those of whichever heard the panel best,
  so trust `transport` in a download from that version.
  Back-to-back connects in poll mode are one entry with a count (`times`).
- **disconnected:** the reason the session gave, such as `no data for 90s` or
  `the link was closed from outside`. A stop or a finished poll is not a drop
  and is not recorded.
- **connect_failed:** the error, and each adapter's or proxy's connections in
  use at that moment (`slots`: in use, total, and the devices holding them).
- **session_restarted** (from 3.9.0b2): the data stopped while the Bluetooth link
  stayed up, so the session was started again on that link, with the `reason` and which
  `attempt` it was. A `connected` after it is the same link carrying on. In older
  versions this only shows as a `connected` with `times` above 1.
- **record_resumed** (from 3.10.0b1): Home Assistant or the integration started again, and
  the record carried on. `times` counts restarts with nothing between them.
- **repair_asked** and **no_route:** when the integration raised a repair.
- **proxy_offline** (from 3.9.0b4): the only way to the panel is a proxy that is offline,
  with its name.

Beside the events are the figures the diagnostic sensors show (last disconnect
and its reason, failed connects in a row, connected via, signal strength), and
`bluetooth_slots`: every adapter's or proxy's connections in use when the file
was downloaded. `integration_version` is read off the running code.

From 3.8.1b5 the file also answers what used to be asked by hand:

- **`esphome_proxies`:** each ESPHome Bluetooth proxy's ESPHome version, build
  time, board and whether Home Assistant can reach it, plus its uptime, Wi-Fi
  signal, free memory and last reset reason if it has sensors for them. Its IP
  address and Wi-Fi name are not included.
- **`held_for`**, beside `held_by` wherever connections in use are listed: what
  is holding each one. `this panel`, the integration that owns the device (such
  as `bms_ble`), or `unknown device`. `this panel` while the integration is
  disconnected suggests a link stuck on the proxy.
- **`panel_heard_by`:** every adapter or proxy that hears the panel now, with
  its signal strength.
- **On each disconnect:** how long the link had lasted (`connected_for_s`), the
  connections in use and whether each proxy was reachable (`proxies_online`).
  On each connect through a proxy: its `esphome_version`.
- **`recording_since`:** when the record began, so a restart shows.
- **`firmware`** on each device on the bus, the panel and heater included.

It cannot say whether the Truma phone app was open or how the panel was fitted.

From 3.10.0b1 the record is kept over a restart of Home Assistant, and so are the **Last
disconnect** sensors. Events are saved after 15 seconds, so a sudden power cut can lose the
latest. Before that version a restart empties the record: download the file before
restarting. Addresses in it, including those of the
devices holding a proxy's connections, are redacted like the rest; the counts
stay.

## The requirements record

From 3.9.0b1 `requirements` holds the result of the
[requirements check](connectivity.md#the-requirements-check): the minimum versions, how
things are `now`, and a `record` that survives a restart. The record has the first check
(the day the panel was added, or the first run of a version with this check) and the
latest 19 changes, oldest first. A new entry is made when the integration, Home Assistant,
the kernel, a local adapter, or a proxy's version changes. Each has:

- `since`, when it was first seen (UTC), and the versions, `local_adapters` and `proxies`
  at that point;
- `problems`: `old_home_assistant`, `old_proxy`, `dongle_kernel` or `listen_only`;
- `connected_via`, the adapter or proxy that last carried the panel on that setup,
  `last_connected`, and `drops`, how many times the connection was lost.

So "worked on one version, dropped after the next" can be read straight off it. Adapter
names are kept without their Bluetooth address.

## The panel timeline

From 3.9.0b4 `panel_timeline` lists what changed on the Truma side and when (UTC),
oldest first. It survives a restart of Home Assistant, and keeps the first look and the
latest 49 changes:

- **`first_seen`:** each device's software, the error catalogue, how many values the bus
  publishes, and `panel_updated_from`, the version the panel says it had before;
- **`software_changed`** and **`error_catalogue_changed`:** `from` one version `to`
  another;
- **`values_added`:** values the panel did not send before, as after an update, and
  **`device_added`** for a new device;
- **`fault_raised`** and **`fault_cleared`**, with the device and the code;
- **`clock_offset_changed`:** minutes the panel's local time is ahead of UTC. Only panels
  with software 3.6 or later send their local time.

Everything but a fault is noted once two looks a minute apart agree. A value the panel
has *stopped* sending can't be seen here, because its last reading stays on the bus.
Together with the connection record and the requirements record, this shows whether a
problem began with the panel, Home Assistant or this integration.

`contested_topics` names the topics more than one device publishes on that
vehicle — usually none, which is why a single flat view of the bus looked
correct for so long. `unattributed` holds anything that arrived without a usable
source address; nothing reads it, and it should be empty.

A download can be read back with the
[dump tool](development.md#dumping-the-bus-without-home-assistant), which prints
the same bus device by device without Home Assistant in the way. The downloads
this project has learned from are kept in [`dumps/`](../dumps/README.md).

From 3.8.2 serial numbers, `Identify.UniqueID` and `Identify.CertThumb` are
redacted too, because each names one particular unit and these files are posted
in public. A value under any of those names shows as `**REDACTED**`, and the same
value is removed wherever else it appears. The gas-bottle sensors answer with a
label where others have a serial, such as `LC-Rechts`, and those labels stay. The
serial number itself is still on the device's page in Home Assistant.

The BLE address, the panel's name, the discovery keys and the persisted app
identity (`muid` / `uuid`) are redacted: the address is a private address that
still pins the panel to a location, and the identity is what the panel bonds
against.

For addresses, redaction runs twice, because the two halves of a download hide
one differently. By **key name**, which covers the config entry, where the keys are
Home Assistant's own. And by **value**, which covers everything: any string
anywhere that is shaped like a BLE address, or like the panel's advertised
`iNetX-xxxxxx` name, whose last three bytes are its identity address.

The value pass is what reaches the bus, where key names are the panel's
vocabulary rather than ours and say nothing about what they hold. The
gas-bottle sensors publish their own addresses as ordinary parameters —
`BluetoothDevice.BleAddress`, described as a string like any other, and with
`BleAddressType: 0` saying they are *public* addresses rather than rotating
ones. Any download taken before
[#35](https://github.com/rpodgorny/hass-truma-inetx/issues/35) was fixed
carries those in clear text.

It is also what reaches the discovery keys, where the address hides from a
redactor that works on key names — Home Assistant serialises the key as
`"repr": "DiscoveryKey(domain='bluetooth', key='…', version=1)"`. Any download
taken before *that* was fixed carries the panel's address in that string,
including the three attached to
[#22](https://github.com/rpodgorny/hass-truma-inetx/issues/22).

So: scrub any download taken before these fixes before re-posting it, and take
the serial numbers out of one taken before 3.8.2.
`tools/import_dump.py` hunts the same shapes and refuses to file a dump where
one survives.

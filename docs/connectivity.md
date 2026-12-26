# Reaching the panel

[← README](../README.md)

The panel advertises a **fast-rotating Resolvable Private Address** and accepts
an encrypted reconnect only from a client that puts that current address on air.
Two kinds of hardware manage that, either is enough:

- a local Bluetooth adapter on a host whose kernel or controller resolves the
  address;
- an [ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy.html),
  whose ESP-IDF controller resolves it itself and therefore works on any host.

A local adapter is not a fallback and a proxy is not a requirement. Which one
you have decides. On Linux the kernel version decides whether the first is
available at all:

- **Below 6.19** a local adapter reconnects fine. `hci_connect_le()` substitutes
  the peer's cached RPA for the identity address before putting a connection on
  air, so no LL Privacy and no proxy is needed. Kernel 6.12 — the Pi 5 in
  [#13](https://github.com/rpodgorny/hass-truma-inetx/issues/13) — is in this
  range, and `14b06c3a88f7` has not been backported to any 6.12, 6.17 or 6.18
  stable release.
- **6.19 and later** it usually does not. Commit
  [`14b06c3a88f7`](https://git.kernel.org/pub/scm/linux/kernel/git/torvalds/linux.git/commit/?id=14b06c3a88f7)
  keeps the identity address all the way to the controller, so the panel never
  hears the connect. A local adapter then works only if the controller supports
  LL Privacy *and* BlueZ has programmed the panel's IRK into its resolving list,
  which currently does not happen for dual-mode bonds
  ([bluez#2356](https://github.com/bluez/bluez/issues/2356)).

A kernel fix is
[posted to linux-bluetooth](https://lore.kernel.org/linux-bluetooth/20260908012048.3681904-2-radek@podgorny.cz/)
and working its way upstream. Until it lands, a proxy is what works on 6.19+.

Older reports in this repo claim BlueZ can never do this. Wrong: the adapters
tested happened to run kernels carrying the regression.

## The requirements check

From 3.9.0b1 the integration checks what it can see of all this, and warns. It never
blocks: an older setup may work.

| Checked | Warns when |
| --- | --- |
| Home Assistant | older than 2025.3 |
| Each ESPHome Bluetooth proxy | its ESPHome version is older than 2026.12.0, whether or not it hears the panel |
| Local Bluetooth adapter | the Linux kernel is 6.19 or later and there is no ESPHome proxy |
| Connections | everything Home Assistant listens with is listen-only (when adding a panel only) |

Adding a panel shows the warnings before the pairing step. After that it checks every
hour and raises them under Settings → **Repairs**. Each goes away by itself at the next
check once it is fixed, or select **Ignore**.

The repair for an old proxy offers to start the update, if the proxy's ESPHome update
entity is enabled and offers a new enough version, or shows the steps. It can also turn the
proxy off so that the panel uses this computer's own adapter, where there is one that could
work. That disables the proxy's whole ESPHome device, so everything else on it stops too,
and the panel has to be paired with the other adapter. Enable it again under Settings →
Devices & services → ESPHome.

It cannot see a proxy's scan settings, so it won't warn about those (see below). What it
found is kept for the [diagnostics download](diagnostics.md#the-requirements-record).

## Who picks the path

**Not the integration.** Home Assistant picks, and re-picks at every connect,
scoring each path by signal, by how often connects to that address have already
failed on that adapter, by connects in flight and by free connection slots.
`logger: logs: habluetooth: debug` shows the paths found and the ranking.

The integration decides which *address* to dial, learned per host: the first
session that works records whether this panel answers on a rotating address or
on its identity address, and later connects start there. A host whose answer
changes — kernel upgrade, moved proxy — falls back to the other kind by itself,
costing one attempt rather than the connection.

The learned answer is in the [diagnostics download](diagnostics.md) as
`address_kind`, beside `session_transport` — `proxy` or `local`, the adapter the
last session that came up actually ran over. Nothing dials on that; it is there
because a host can bond over one adapter and then run every session over the
other, and a download naming only the address cannot say so.

## Running a proxy

Stock firmware is enough; nothing custom is needed.

**Use ESPHome 2026.12.0 or later on the proxy.** Earlier versions have two faults that
matter here:

- **Before 2026.12.0**, a failed connection to one device could also drop another
  device's working connection on the same proxy
  ([esphome#23840](https://github.com/esphome/esphome/issues/23840)). The proxy's radio
  could go on holding the dropped link, so the device would not connect again until it was
  power-cycled. It needs two or more devices connecting through the same proxy, such as
  the panel and a battery monitor.
- **2026.10** is built on ESP-IDF 5.5.6, which can erase the panel's pairing keys from the
  proxy when a paired panel reconnects. The connection then works until something
  interrupts it, and cannot be made again without pairing afresh.
  [Fixed in 2026.11.0](https://github.com/esphome/esphome/pull/22559). After updating a
  proxy from 2026.10, pair once more with **Reconfigure**.

Updating the ESPHome app in Home Assistant is not enough: install the new version on the
proxy as well.

```yaml
esp32:
  framework:
    type: esp-idf   # required: more connection slots + in-controller RPA resolution

bluetooth_proxy:
  active: true
```

**Tested boards:** an ESP32 NodeMCU WROOM-32 (CP2102 USB chip, USB-C), on stock
ESPHome with the config above: a user paired a panel with a Combi D 6 E fresh
through it and everything works. Other ESP32 boards should work the same way.

**Listen-only proxies don't work.** The panel needs a proxy that can make connections.
Shelly and SMLIGHT devices, and ESPHome on BK72xx or LN882x boards, only listen for
adverts. An ESP32-S2 has no Bluetooth at all.

**Keep ESPHome's default scan settings.** The proxy has one radio, and it uses it
for listening for adverts, keeping the panel connected, and Wi-Fi. If the YAML
has an `esp32_ble_tracker:` section with `scan_parameters:`, don't set
`active: false` or a `window` close to the `interval`:

- A long scan window leaves less radio time for the panel's connection. The panel
  can then miss its check-ins and drop, connections can fail to start, and
  changes are slower to reach it. A weak Wi-Fi signal makes this worse.
- Passive scanning (`active: false`) never receives the panel's name, which
  Home Assistant needs to find a panel that isn't paired yet.

If you've changed these settings, say so when you report a problem. The iNet X
panel is fussy about its Bluetooth link, so small differences matter.

Put the proxy **within a few metres of the panel**. Distance shows up as
`ESP_GATT_CONN_FAIL_ESTABLISH` connect failures rather than a clean error.

**A proxy holds only a few connections at once** (three by default), shared by
every integration that uses it. A battery monitor or another device that keeps
its link open takes one for good. With none free, pairing fails at the connect
with a timeout or `ESP_GATT_ERROR`, which looks like a range problem. Home
Assistant shows the count under Settings → Bluetooth (for example "2/3 active
connections"). From 3.8.1b2 a failed pairing says so when every slot is taken,
and the log lists what holds them. Restart the proxy, or turn the other
integration off while you pair.

**Where you can, give the panel an ESP32 of its own.** A proxy shared with a
battery monitor or other Bluetooth devices splits its one radio and its few
connections between them, and before ESPHome 2026.12.0 a fault on one device's
connection could drop the panel's too. A separate ESP32 just for the panel
(they're cheap) rules all of that out. Place it within a few metres of the
panel, and leave the other devices on their own proxy.

When connects keep failing while the panel is advertising nearby, Home
Assistant shows a re-pair card titled **Authentication expired**. That is
Home Assistant's own name for it; nothing has expired. From 3.8.1b3 a second
card sits beside it, **Can't connect to … although it is in range**, saying
which adapter or proxy hears the panel, how strongly, and how many connections
each is using, with whether any is full. It clears itself on the next good
connect.

The panel's device page also has diagnostic sensors for the link: **Last
disconnect**, **Last disconnect reason**, **Failed connects in a row**,
**Connected via** and **Signal strength** (off by default). They stay readable
while the link is down, and their history shows patterns such as a drop at the
same time every night. The diagnostics download has the
[last 30 connection events](diagnostics.md#the-connection-record).

If the integration hears the panel advertising but cannot connect to it
repeatedly, it raises an issue under Settings → **Repairs** saying so, rather
than leaving the entities unavailable with no explanation. It stays quiet while
the panel is switched off or out of range — not the same fault — and clears the
issue on the next successful connect.

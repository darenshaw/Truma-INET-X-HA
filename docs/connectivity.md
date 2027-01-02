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

**We recommend a standalone proxy:** an ESP32 used only for the Truma panel. It runs
normal ESPHome with the [full code below](#full-code-for-a-standalone-proxy).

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

### Full code for a standalone proxy

> [!IMPORTANT]
> **The `on_boot:` code is needed.** Without it, the panel can stop accepting the ESP32
> after any drop or restart, and Truma stays offline until you switch the panel off and
> on. A standard ESPHome proxy doesn't include it.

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
and any `ota:` password. `esp-idf` and `active: true` are both required.

### The identity key setting

When an ESP32 pairs, it also gives the panel a private "identity key". After the
connection closes, the panel then seems to ignore that ESP32 until the panel is switched
off and on. The `on_boot:` part of the code stops the ESP32 sharing that key, so it's
needed on any ESP32 proxy used with the panel. Credit goes
to [Moormerlander's ESP32 project](https://github.com/Moormerlander/esphome-truma-inetx),
which found this first.

- **Tested so far:** on the developer's panel, Truma reconnected by itself after an
  integration reload, a full Home Assistant restart and a hard restart of the proxy.
  That's one panel, so please report how yours gets on in
  [issue #28](https://github.com/darenshaw/truma-inet-x-ha/issues/28).
- **What it doesn't do:** it should help the panel come back after a drop. It may not
  stop the drop itself.
- **It only affects new pairings.** If the ESP32 was already paired, install the code and
  then pair again.

### Pairing through the proxy

**Only this ESP32 should be on while you pair.**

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

Home Assistant chooses again each time it connects. If another proxy or adapter that can
make connections is also close to the panel, it may try that one, which isn't paired.
**Connected via** shows which was used last. If it keeps choosing the wrong one, move the
other one further from the panel.

### Boards, settings and placement

**Tested boards:** an M5Stack Atom (`m5stack-atom`), the developer's own proxy, with the
`on_boot:` part of the code above. Also an ESP32 NodeMCU WROOM-32 (CP2102 USB chip, USB-C), on stock
ESPHome with `esp-idf` and `active: true`, before the `on_boot:` part was added: a user paired a panel with a Combi D 6 E fresh
through it and everything works. Other ESP32 boards should work the same way.

**Power the proxy from a supply that stays on, not from a light circuit.** If switching
the lights off also switches the proxy off, Home Assistant loses the panel and can't turn
the lights back on.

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

**Why an ESP32 of its own?** A proxy shared with a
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

From 3.9.0b4 there is no re-pair card while the only way to the panel is a Bluetooth
proxy that is offline. A repair says **The Bluetooth proxy for … is offline** instead,
after three failed attempts. Check the proxy's power and Wi-Fi; there is no need to pair
again. It clears itself on the next good connect.

The panel's device page also has diagnostic sensors for the link: **Last
disconnect**, **Last disconnect reason**, **Failed connects in a row**,
**Connected via** and **Signal strength** (off by default). They stay readable
while the link is down, and their history shows patterns such as a drop at the
same time every night. The diagnostics download has the
[last 50 connection events](diagnostics.md#the-connection-record).

**An alert on your phone.** From 3.9.0b1, **Configure** on the integration lists the phones
that have the Home Assistant app. Tick the ones to tell when the panel has been offline for
the time you set (2 minutes or more, 10 to begin with). They get one message, and another
when it is back. Shorter drops send nothing. Home Assistant needs an internet connection
to reach a phone, and a panel you switch off yourself counts as offline too. For water tank
alerts, see [Entities](entities.md#tank-level-alerts).

If the integration hears the panel advertising but cannot connect to it
repeatedly, it raises an issue under Settings → **Repairs** saying so, rather
than leaving the entities unavailable with no explanation. It stays quiet while
the panel is switched off or out of range — not the same fault — and clears the
issue on the next successful connect.

# Entities

> On an **Alde Compact 3020**, see [Alde Compact 3020](alde-3020.md) for the entities that setup actually gets and what each one does.

[← README](../README.md)

Every entity sits on the bus device that reported it, below the panel — see
[the bus model](bus.md).

| Entity | Platform | Notes |
|---|---|---|
| Truma iNet X | `climate` | Whichever modes the panel offers — Off / Heat / Fan-only everywhere, plus Auto, Cool or Dry where the vehicle has them. Offers only the control the current mode uses: the target temperature while heating or cooling, the fan speed as the fan mode (`off`, `1`–`10`) while venting. The setpoint follows the mode, because the panel keeps a separate field behind each one: heating writes the heater's, cooling writes the air conditioner's own, and each field's range is the one its owner describes (5–30 °C heating, 16–30 °C cooling). Also reports what the appliance is *doing* — heating, cooling, venting or standing by at target — taken from the running mode's own `Active` flag, which is what colours and labels a thermostat card (#30). On an Alde, presets choose the heat source: see [Heat source presets](alde-3020.md#heat-source-presets) |
| Room temperature | `sensor` | °C |
| Water temperature | `sensor` | °C |
| Internal temperature | `sensor` | °C |
| Outside temperature | `sensor` | °C — `AirHeating.ExtTemp`, the heater's own outdoor sensor, or `Temperature.ExternalRaw`, a sensor wired to the iNet X panel, as a Combi can have. Only where one is reported as fitted |
| Supply voltage | `sensor` | V |
| Water heating | `select` | Off / Eco (40 °C) / Comfort (60 °C) / Hot (70 °C) — the steps the panel offers |
| Electric heating | `select` | Supplemental electric element: off / 900 W / 1800 W — the steps the panel offers. Only where the vehicle has the element |
| Heating mode | `select` | `AirHeating.Mode`: Fast / Comfort — how hard the heater works on the air, the panel's own "fast" setting. Only where the heater reports it |
| Diesel burner | `switch` | Only where the heater has a diesel burner |
| Gas | `switch` | Whether the heater may use gas (`EnergySrc.GasLevel`), the panel's own gas off / on. The state is what the heater reports, never the request: a Combi keeps gas off while another source is available, and switches it back on by itself if the last source is removed while heat is still needed. Says nothing about gas actually arriving. Only where the heater burns gas. On a Combi this was a read-only `binary_sensor` until 3.8.0 |
| Fan level | `number` | 0–10 |
| Heating | `binary_sensor` | Whether the appliance is making heat right now, by whichever source is doing it — not a flame: measured on a Combi 6 E with the gas off at the appliance and the 1800 W element carrying the load, the parameter (`System.FlameStatus`, Truma's name) followed the element, switching 1 → 2 within a second of the shore draw falling from 1703 W to 36 W (#27). Standing by reads off |
| BLE connection | `binary_sensor` | Diagnostic — is the panel connected |
| Last disconnect | `sensor` | Diagnostic — when the link last dropped (a stop or a finished poll does not count) |
| Last disconnect reason | `sensor` | Diagnostic — why, in the session's words |
| Failed connects in a row | `sensor` | Diagnostic — attempts that failed since the last one that worked |
| Connected via | `sensor` | Diagnostic — the adapter or proxy that carried the last connection, or `proxy` / `local` where Home Assistant does not say which. In 3.8.1b3 it named the one that heard the panel best, which could be a different one |
| Signal strength | `sensor` | Diagnostic, off by default — the panel's signal in dBm: at the adapter that carried the last connection, or the strongest heard at a failed attempt |
| Fresh water | `sensor` | % — only where the vehicle has a tank sensor |
| Grey water | `sensor` | % — only where the vehicle has a tank sensor |
| Fresh water pump | `switch` | Only where the vehicle has one |
| Internal lights | `switch` | `Switches.InternalLights`: all the inside lights together. Only where the vehicle's electrical block reports it, which Truma says needs an iNet X Pro Panel. Switching not yet tried on a vehicle |
| External lights | `switch` | `Switches.ExternalLights`: the outside light, as above |
| Grey water heating | `binary_sensor` | `Switches.GWHeatingMode`, taken to be the heater that keeps the grey water tank from freezing. Read-only for now. On means switched on, not necessarily heating, and it can be reported where no heater is fitted |
| Water boost | `switch` | `WaterHeating.BoostMode`. Only where the heater reports it |
| Energy source priority | `select` | `EnergySrc.EnergySourcePrio`: Electric / Gas — which source the heater uses first when both are enabled. Only where the heater reports it (an Alde Compact does) |
| Air heating active | `binary_sensor` | `AirHeating.Active`: on while the heater is heating the air right now, off when it is off or idle at temperature. Only where the heater reports it |
| Faster water heating | `switch` | `WaterHeating.FasterHeatingMode`. Only where the heater reports it |
| Faster water heating time | `sensor` | Diagnostic, seconds — the duration beside it. Only where the heater reports it |
| Gas bottle level | `sensor` | % — one per Truma LevelControl sensor, on the sensor's own device |
| Gas bottle contents | `sensor` | kg — the same bottle by weight, `GasBtl.FillLevelW` |
| Gas bottle temperature | `sensor` | °C, as the bottle sensor measures it |
| Gas bottle remaining (raw) | `sensor` | Diagnostic, disabled by default — `GasBtl.RemTime`, unitless on purpose: the name says time, the panel shows neither, and nothing measured says what it counts |
| Sensor battery | `sensor` | Diagnostic, % — a Bluetooth sensor's own battery, on that sensor's device |
| Cooling temperature | `sensor` | °C — what the air conditioner measures. Only where the vehicle has one |
| Cooling level | `select` | `AirCooling.Mode`: Low / Mid / High / Max / Night / Auto — the unit's own names for the stages, and how hard it runs, on its own device |
| Cooling | `binary_sensor` | Whether the air conditioner is running, as opposed to standing by — `AirCooling.Active` 2 is the unit awake with its compressor off, measured on a FreshJet at 336 W against a 311 W base load (#23) |
| Cooling status | `sensor` | Diagnostic — off / running / idle, the same three states as **Heating status**, with the wire value in the `raw` attribute |
| Refill mode | `switch` | The panel's "refill" button: while it is on the tank sensor measures continuously and the panel sounds a tone at full. Only where the vehicle has a tank sensor |
| Shore power | `binary_sensor` | Whether 230 V is connected. The panel publishes it (`System.Plugged`) and so does an electrical block (`LinePower.Plugged`); a vehicle with both gets one on each device, which is two sources rather than one reading |
| Fault | `binary_sensor` | Whether the appliance is reporting an error at all, on the appliance raising it |
| Fault code | `sensor` | Diagnostic — the code itself, to look up in the manual. An appliance can raise several at once, so the state is the one it listed first and the attributes carry `count` and the whole `errors` list, plus the `severity` and `resettable` of the one in the state. Unknown while there is no fault: 0 would be a code nobody can look up |
| Reset fault | `button` | Clears the fault, the way the panel's own reset does. Offered only while the appliance is raising something it calls resettable — a window left open above the heater is not |
| Timer *n* | `switch` | Arms or disarms one of the panel's six timer slots. Only the filled slots appear: a panel publishes all six whether or not it has six timers, and marks the empty ones unavailable. Filling one at the panel makes its switch appear within seconds. The timer itself (times, days, name) is read-only — the panel describes it with `perm` 0 — so timers are set up at the panel and switched on or off here. All six appear with [Only create entities for detected hardware](#showing-every-mapped-entity) turned off |
| All Home Assistant timers | `switch` | On the **Timers (HA)** device. Master on/off for the Home Assistant timers: off ends anything running and starts nothing; back on, each timer runs again from its next start. See [timers card](card.md#timers-card) |
| Timer *name* | `switch` | On the **Timers (HA)** device, one per Home Assistant timer: arms or disarms it. Set up on the timers card or with the **Set timer** / **Delete timer** actions |
| Panel clock | `sensor` | Diagnostic — the clock the timers fire off, as the panel keeps it. The integration sets it at every connect, so a timer an hour out has something to look at |
| Demo mode | `binary_sensor` | Diagnostic, disabled by default — whether the panel is staging its readings instead of measuring them. Read here, never written |
| No heat source selected | `binary_sensor` | On when heating or hot water is on and every heat source the heater has (gas, diesel, electric) is off, so nothing can heat. From 3.9.0b1; the basic card shows it as a warning |
| Requesting energy | `binary_sensor` | Diagnostic — whether the appliance is asking for gas, diesel or electricity right now, on the appliance asking |
| Logic supply | `sensor` | Diagnostic, disabled by default — V, the panel's 5 V rail beside its 12 V supply |
| Time since last touched | `sensor` | Diagnostic, disabled by default — seconds since anybody used the panel. Off because it counts up on every update |
| Fault reset window | `sensor` | Diagnostic, disabled by default — seconds the appliance will keep accepting a reset |
| Power mode (raw) | `sensor` | Diagnostic, disabled by default — `PowerMgmt.PwrMode`, unlabelled: nothing measured says what its values mean |
| Temperature source (raw) | `sensor` | Diagnostic, disabled by default — which probe the panel takes the room temperature from |
| Climate state (raw) | `sensor` | Diagnostic, disabled by default — `RoomClimate.Active`, which reads 4 while heating. The panel gives it type 107, not the 105 of the `Active` family, so it is not a tri-state and the 4 is not an odd fourth state of one |
| Display brightness | `number` | Config, % — the panel's daytime brightness |
| Night brightness | `number` | Config — the panel's dark-mode step, 1–10 on the panel measured |
| Display timeout | `number` | Config, seconds |
| Screensaver | `switch` | Config |
| Temperature offset | `number` | Config, disabled by default — °C in 0.1 steps, ±5. `Temperature.Offset`, tenths on the wire. A panel may publish it as unavailable (an Alde 3020 does), in which case a change may have no effect |
| Starter battery | `sensor` | V — only where something reports `VBat.Voltage` |
| Leisure battery | `sensor` | V — only where something reports `L1Bat.Voltage` |
| Leisure battery type | `sensor` | Diagnostic: AGM, gel, lead-acid or LiFePO4, as set on the van's electrical block (`L1Bat.Type`) |
| Solar charging current | `sensor` | A — `BatteryMngmt.SolarCharging`, only where the van's electrical block reports it. Thousandths of an amp on the wire, like the battery current |
| Heating status | `sensor` | Diagnostic — off / running / idle. Measured three times: a Combi 6 E against a shore-power meter (#15), a Combi 4 gas at the panel (#24), and a FreshJet roof unit on the same `AirCooling.Active` triple (#23): *idle* is the appliance on with the room already above its target, which the flag beside it cannot say. The wire value stays in the `raw` attribute, and a value nobody has named yet reads unknown rather than being folded into a state it does not belong in |
| Free slots | `sensor` | Diagnostic — how many bonds the panel has left, summed over the breakdown by device kind it publishes. On its own Bluetooth management device |
| Connection state | `sensor` | Diagnostic — the panel's own view of the link, `BleDeviceManagement.BleConnState` |
| State | `sensor` | Diagnostic — the raw `BleDeviceManagement.State` value |

### Alde Compact only

An Alde Compact behind the panel publishes some of the same parameters as a Combi and means them differently, so it gets this in place of the Combi's. Which make a heater is comes from its own `Identify.Supplier`. Full detail: [Alde Compact 3020](alde-3020.md).

| Entity | Platform | Notes |
|---|---|---|
| Hot water | `switch` | `WaterHeating.Active` as on/off. The Alde has no temperature steps for hot water, so it gets this in place of the Combi's *Water heating* select |


The climate mode list and the three selects' options are not fixed: the panel
enumerates each parameter for the vehicle it is installed in. A van with no air
conditioner lists no cooling mode; a heater without the electric element does
not list 1800 W. The entities offer what the panel offers, falling back to the
full list where it describes nothing. The panel's own names for the values are
never shown — they arrive in the panel's display language, and the labels here
stay translatable.

Everything marked "only where" is created the first time the hardware behind it
reports a value, not up front. Vehicles differ far more than the protocol does —
a Combi D has no electric element and its panel never mentions the parameter, a
gas/electric Combi has no diesel burner, most vans have no tanks and no
electrical block — and an entity permanently unknown because the hardware does
not exist looks exactly like one unknown because the integration is broken.

The timer switches are the one "only where" driven by a flag rather than by
the parameter arriving. A panel has six fixed slots and always publishes all
six, with `avail` 0 on the empty ones, so only the filled slots get a switch.

## Tank level alerts

From 3.10.0b1 Home Assistant can send a message to your phone when fresh water runs low or
grey water is getting full. Once the panel has reported a tank level, **Configure** on the
integration (Settings → Devices & services → Truma iNet X) lists the phones that have the
Home Assistant app. It's off until you tick one, and separate from the offline alert.

- **Levels:** fresh water at or below 25% and grey water at or above 75%, unless you
  change them. Many tank sensors only measure in quarters.
- **Timing:** the level has to hold for 5 minutes, so water moving about while you drive
  doesn't set it off.
- **Repeats:** you get one message per tank. The next comes only after the tank has been
  filled or emptied at least 5% past the level you set, also after a restart.

Nothing is sent while the panel is offline.

## Showing every mapped entity

By default an entity is created only once the hardware behind it reports, as
the table above describes. The integration's options (Settings → Devices &
Services → Truma iNet X → **Configure**) have a switch for this:

| Option | Default | Effect |
|---|---|---|
| **Only create entities for detected hardware** | On | **On:** entities appear only for hardware the panel reports, as described above. **Off:** every entity in the table is created, whether or not this vehicle has the hardware |

With the switch **off**:

- Every mapped parameter that no device on your bus publishes gets an entity on
  a placeholder device below the panel, one per kind of hardware:

  | Placeholder device | Stands in for |
  |---|---|
  | **Truma Combi** | Combi / Aventa heating, hot water, energy source, flame, air circulation |
  | **Power unit** | Nordelettronica NE315, Schaudt EBL and other 12 V power units: leisure battery, solar charging, D+, 12 V supply, mains, lights |
  | **Air conditioner** | Truma Aventa and other air conditioners: cooling, dehumidifying, ambient light |
  | **Water tanks** | Fresh and grey water levels, water pump, grey water heating |
  | **Gas bottles** | Truma LevelControl gas bottle sensors |
  | **Other** | Panel extras this panel does not publish, such as empty timer slots |

  These entities are always *unavailable*: there is no hardware behind them.
  Hide or disable a whole device you don't need, or use them to see what the
  integration would offer with the hardware fitted. Placeholders made before
  3.6.4 keep their entity ids (they start `not_detected_`); new ones are named
  after their placeholder device.
- Placeholders are created only once parameter discovery has finished, so a
  parameter that is just slow to arrive is not mistaken for missing hardware.
- Empty timer slots (the ones the panel marks unavailable) are created too.
- The panel's own **Outside temperature** is the exception: it is created only where
  the panel says a sensor is wired to it, whatever this option is set to.
- If the hardware turns up later, its real entity is created on its own device,
  named by the hardware itself (for example *Combi 6 E*, *EBL25x 5* or
  *FreshJet 6*) and hung off the panel, and the placeholder is removed from the
  entity registry, so it is never listed twice.

Turning the switch back **on** removes the placeholder devices, their entities and
the empty timer slots. Changing the switch reloads the integration; Home
Assistant does not need a restart.

Separately from the switch, the last known bus is saved in the integration's
storage. After a restart with the vehicle switched off or out of Bluetooth
range, every entity is created anyway and stays *unavailable* until the panel is
heard again, instead of disappearing until then.

## Raw values for hardware this does not know

Everything above is a parameter somebody has measured and named. A panel
publishes more than that, and a vehicle with hardware nobody here has seen — a
different heater, another make of air conditioner, a power unit — publishes
things nothing above reads at all.

So every parameter that has no row of its own gets a **raw sensor** on the
device that sent it, named after the parameter itself: *Switches.FloorHeatingInstalled
(raw)*, *VBat.State (raw)*. They are diagnostic and **disabled by default**, so
nothing changes on a device page until you go looking. To see them, open the
device, expand the hidden entities and enable the ones you want.

- A number reads as a number and graphs like any sensor. Text reads as text. A
  list or structure reads as compact JSON, with the structure itself in the
  `value` attribute. Nothing is longer than Home Assistant allows.
- The attributes say where it came from: `topic`, `parameter`, `bus_address`,
  and what the device said about it — its `type`, `min`, `max`, any `enum`
  names, and `writable_on_device`.
- They are **read-only**, whatever `writable_on_device` says. Writing a value
  nobody has measured is how an appliance gets told something it did not
  expect.

Left out, because something else already shows them or they mean nothing to
read: parameters with an entity above, the values the climate entity reads,
the housekeeping topics (`Identify`, `Install`, `Transfer`, `TimeAndDate`,
`DeviceManagement`, `BleDeviceManagement`), the panel's timer slots, and the
commands `System.Beep`, `System.FactoryReset` and `System.Search`.

How many to expect: the Alde van behind this build has six (five on the panel,
one on the heater). The Combi van in [dumps](../dumps/README.md) would have
fifteen, among them `Switches.FloorHeatingInstalled`, `VBat.State` and the
fresh and grey water `State`.

If one of them turns out to mean something, a screenshot of it changing as you
work the appliance is what turns it into a real entity — please
[open an issue](https://github.com/darenshaw/truma-inet-x-ha/issues).

## What the panel offers and this does not

A panel publishes rather more than it shows. Four are left alone on purpose.

`System.FactoryReset` and `Install.InstallNow` are writable, and are a factory
reset with no undo and a firmware flash over a link that drops when the van is
driven. Neither is worth one tap in a dashboard.

`System.DemoMode` is writable too, and is read without being offered: in demo
mode the panel stages every reading, so switching it on is not worth offering.
The entity that reads it is disabled by default.

`Panel.Language` is writable and the panel publishes no list of what it accepts,
unlike every other enumerated parameter it describes. A guessed value would
change the language of the panel in the vehicle, so it waits for somebody to
change it at the panel and read back what the value became.

`System.Beep` is a write-only array of ten frequency-and-duration pairs, and
nothing measured says what the units are — so the "find the panel" button it
would make is a tone nobody has heard yet.

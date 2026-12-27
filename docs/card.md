# Dashboard card

[← README](../README.md)

The integration ships a thermostat card whose dial follows the mode: it sets the
temperature while heating, the fan speed while venting, and is disabled while
off. Home Assistant's own climate dial is bound to temperature and humidity
only, and climate fan modes are arbitrary strings rather than a numeric range,
so core cannot put fan speed on an arc.

Under the dial, the power button switches heating off and on, and there is one
button for each mode the heater has. An Alde has no fan mode, so it shows no fan
button.

On an Alde, a **Heat source** list under the mode buttons picks gas, electric
1, 2 or 3 kW, or gas plus electric: the thermostat's
[presets](alde-3020.md#heat-source-presets). It shows *None on* while both are
off. A heater without presets, such as a Combi, shows no list. From 3.9.0b1 a warning
appears when heating or hot water is on with every heat source off.

**Nothing to install.** The integration serves the card at
`/truma_inetx/truma-climate-dial-card.js` and registers it with the frontend, so
it arrives and updates with the integration. Add it the ordinary way: edit a
dashboard, **+ Add card**, search for *Truma*. The picker shows a live dial and
the editor opens with this integration's climate entity already filled in — the
card carries a `getStubConfig` and a `getConfigForm`. Only the name is left, and
it is optional.

The **By entity** tab will not offer it: Home Assistant builds those suggestions
from core card types alone, and a custom card has no way in.

In YAML, if you would rather:

```yaml
type: custom:truma-climate-dial-card
entity: climate.truma_inetx_ffb4d1
name: Heating          # optional
```

## Why it ships this way

A HACS repository belongs to exactly one category, so this repository cannot
also be published as a HACS *plugin*. Serving the card from the integration
avoids a second repository to version and tag. The integration version and the
file's modification time are appended to the URL as a query string, because the frontend service worker
caches assets for weeks and a browser hard-refresh does not bypass it — without
a changing URL an updated card would never reach the browser.

The trade-off: `add_extra_js_url` loads the module on every page load for every
user, not only when the card is on screen. About 24 KB.

The card does not reimplement the dial. It instantiates Home Assistant's own
`ha-control-circular-slider` and `ha-outlined-icon-button` and reuses the
frontend's layout CSS, so it inherits upstream's appearance and behaviour. Those
are internal frontend components with no stability guarantee: upstream
restyling arrives for free, an upstream rename breaks the card, which then
renders an explicit error naming the missing component.

## Custom card: dial plus buttons

*Added in `0.9.0b25+alde3020.6`.*

A second card ships alongside the first: `truma-climate-dial-custom-card`,
shown in the card picker as **Truma climate dial (custom)**. It is the same dial,
because it subclasses `truma-climate-dial-card` and waits for that element to
be defined first. Beneath the dial it can add a row of controls for the
heater's switches and selects, so one card covers everything you use day to day.
It does not show the basic card's **Heat source** list: add the switches and
selects you want as buttons instead.

What it adds:

- **Power button** (top right, round). It switches between `off` and the first
  non-off HVAC mode (`heat` when offered), or `power_on_mode` if set. It lights
  while heating is on and dims while it waits for the panel to confirm over BLE.
- **HVAC mode row**, hidden by default (`show_hvac_modes: true`). It shows only
  the modes the entity reports, so an Alde has no fan button, and stretches the
  buttons to the full card width.
- **Two button rows** (`row_1`, `row_2`), up to four buttons each, sharing
  the row width equally.
  - Tap: switches / input_booleans / lights / fans toggle; selects open an
    inline option list; buttons are pressed; anything else opens more-info.
  - Long-press or right-click: more-info.
  - These defaults can be replaced with standard Home Assistant actions:
    `tap_action`, `hold_action` and `double_tap_action` (toggle, more-info,
    navigate, url, perform-action, assist, none; `confirmation:` works too).
    Set them card-wide in the visual editor ("Buttons: interactions") or per
    button in YAML. Taps only wait for a possible second tap when a
    `double_tap_action` is set.
  - Names drop the device prefix ("Alde Compact 3020 HE Electric heating" →
    "Electric heating"). A select lights only when it has an `off` option and is
    not on it.
- **Styling** in the visual editor (colours, opacity, borders, text and icon
  sizes, how "on" is shown: `background` | `border` | `both`). Every key can
  also be overridden per button.
- **Settings (cog) button** (`show_settings_button: true`), top right beside
  the power button or top left (`settings_position`). Its icon
  (`settings_icon`) and its `settings_tap_action` / `settings_hold_action` /
  `settings_double_tap_action` are configurable; by default a tap opens
  more-info for `settings_entity` (or the card's entity).
- **Picture / icon slot** in the corner opposite the cog (`show_picture: true`,
  or set `picture: /local/van.png` or `picture_icon: mdi:caravan`). In the editor,
  **Picture from media** lets you pick an image from the Media folder or upload
  one (stored as `picture_media: {media_content_id: media-source://...}`); it
  takes priority over `picture`. Until one is
  set it shows the entity's icon. `picture_size`, `picture_shape`
  (rounded | circle | square | oblong — a 2:1 wide rectangle, handy for a
  landscape photo), `picture_color` and `picture_background` style it.
  `picture_width` / `picture_height` (px) set an exact size and override
  `picture_size` and the shape's proportions.
- **Hide the header text** with `hide_name: true`. The picture and buttons stay
  in their corners.
- **Icon position** (`icon_position`: `top` | `left` | `right` | `bottom`) and
  **content alignment** (`content_align`: `left` | `center` | `right`), card-wide
  or per button.

```yaml
type: custom:truma-climate-dial-custom-card
entity: climate.alde_compact_3020_he
name: Heating                 # optional
show_power_button: true       # optional, default true
power_on_mode: heat           # optional
show_hvac_modes: false        # optional, default false
state_indicator: border       # background (default) | border | both
icon_position: left           # top (default) | left | right | bottom
content_align: center         # left | center (default) | right
hold_action:                  # default: more-info
  action: more-info
row_1:                        # max 4; entity ids or objects
  - switch.alde_compact_3020_he_water_boost
  - entity: switch.alde_compact_3020_he_hot_water
    name: Hot Water
    icon: mdi:water-boiler
    icon_position: top        # per-button override
    double_tap_action:
      action: navigate
      navigation_path: "#heating"
row_2:
  - select.alde_compact_3020_he_electric_heating
```

The full list of keys is in the header comment of
`frontend/truma-climate-dial-custom-card.js`.

It is served and registered the same way as the base card
(`/truma_inetx/truma-climate-dial-custom-card.js`, through `add_extra_js_url`).
Its URL carries the integration version and the file's modification time, so an
edit to the card reaches the browser past the service-worker cache without a
version bump. It adds about 28 KB to every page load.

## Timers card

![Truma timers card: the list, and a timer open for editing with an overlap warning](images/truma-timers-card.png)

*Sample timers. From 3.6.0.*

`custom:truma-timers-card`, shown in the picker as **Truma timers**, edits the
Home Assistant timers (up to ten). Tap a timer to edit it in place, use its
switch to arm or disarm it, and **+ Add timer** for a new one. Delete asks
first. Saving a timer that overlaps another over the same function shows the
clash in red; confirming saves it, and the later start takes priority.

```yaml
type: custom:truma-timers-card
title: Heating timers   # optional
```

Timers send their settings once at the start and switch off at the end. They
never re-send in between, so the Alde's load monitor and manual changes are
left alone. The rules are in `timer_logic.py`.

**All timers** at the top pauses every timer at once. Off ends
anything running and starts nothing; each timer keeps its own switch, so back
on brings back the ones that were on, each at its next start time. The same
switch is on the **Timers (HA)** device as **All Home Assistant timers**,
beside one switch per timer, for automations -- for example pausing the timers while you are away:

```yaml
automation:
  - alias: Pause van timers while away
    triggers:
      - trigger: state
        entity_id: input_boolean.away   # your own away / frost guard signal
    actions:
      - action: >-
          switch.turn_{{ 'off' if trigger.to_state.state == 'on' else 'on' }}
        target:
          entity_id: switch.alde_compact_3020_he_all_home_assistant_timers  # check yours
```

### Timers from scripts and automations

Two actions do what the card does, without it:

- **Set timer** (`truma_inetx.set_timer`) adds a timer, or changes the one
  named in `timer`. Only the fields given change; a new timer starts from the
  card's defaults (07:00-08:00 every day, heating at 21 °C, gas on, 1 kW).
  An overlap is refused unless `allow_overlap: true`.
- **Delete timer** (`truma_inetx.delete_timer`) deletes the timer named in
  `timer`, ending it first if it is running.

```yaml
# Add a weekend warm-up
action: truma_inetx.set_timer
data:
  name: Weekend warm-up
  start: "08:00"
  end: "10:00"
  days: [sat, sun]
  mode: heating
  temperature: 21

# Later, just change its temperature
action: truma_inetx.set_timer
data:
  timer: Weekend warm-up
  temperature: 22.5

# And remove it
action: truma_inetx.delete_timer
data:
  timer: Weekend warm-up
```

`mode` is `heating`, `water` or `both`; `days` are `mon` to `sun`;
`gas` is left alone by a timer saved while the heater had no gas switch, until
you set it. `priority` and `electric` take the values the heater offers (for an Alde
Compact: `Electric` / `Gas`, and `off`, `1 kW`, `2 kW`, `3 kW`).

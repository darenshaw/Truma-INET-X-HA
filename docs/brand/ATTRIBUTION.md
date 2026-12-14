# Brand assets — attribution and licence

The artwork in this directory, and the icons Home Assistant uses in
`custom_components/truma_inetx/brand/` (`icon.png`, `icon@2x.png`), is **not**
covered by this repository's GPL-3.0 licence. It is the property of its owner and is included under the terms below.

## Truma iNet X system mark

| | |
|---|---|
| Owner | Truma Gerätetechnik GmbH & Co. KG |
| Source | <https://camp.truma.com/wp-content/uploads/2025/05/truma-inet-x-system-logo-wordmark1-dark-rgb.svg> |
| Retrieved | 2026-07-26 |
| Original file | `truma-inet-x-system-logo-wordmark1-dark-rgb.svg` (kept here unmodified, in `docs/brand/`) |

`icon.svg`, `icon.png` and `icon@2x.png` are derived from that file:

- the **"iNet X" wordmark was removed**, keeping only the graphical mark;
- the mark was **re-centred and scaled** on a white circular field, and the
  result exported at 256×256 and 512×512 to meet the
  [Home Assistant brands](https://github.com/home-assistant/brands) icon spec.

No colours, proportions or shapes within the mark itself were altered.

## Where the files live

Home Assistant only accepts its own image names in an integration's `brand/`
folder, so the PNG icons it uses are there and the sources (`icon.svg`, the
original wordmark) and this note are here.

## Why it is here

Home Assistant identifies each integration by the logo of the device or service
it talks to — that is the entire purpose of the `brands` repository, and since
Home Assistant 2026.3 a custom integration may ship the same assets locally.
The mark is used **descriptively**, to identify the Truma iNet X panel this
integration communicates with.

"Truma" and the Truma iNet X mark are trademarks of Truma Gerätetechnik GmbH &
Co. KG. This project is **not affiliated with, endorsed, sponsored by, or
supported by Truma**. Use of the mark here does not imply any such
relationship.

If Truma would prefer the mark not be distributed in this repository, open an
issue and it will be removed promptly.

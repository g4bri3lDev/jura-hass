# JURA integration for Home Assistant: design

Status: approach approved 2026-12-21. Entity list and coordinators proposed, awaiting approval.

## Why

The installed `jura` integration holds a permanent Bluetooth connection, which blocks the J.O.E. app and
occupies a proxy slot, creates about 35 entities and ignores Home Assistant conventions. This one replaces it.

**Goals:** know whether the machine is on, what it needs, and how much was made; brew from automations; follow the
core quality scale so it could be submitted to core later.

**Non-goals:** switching the machine on (not possible over Bluetooth), live tracking of drinks started at the
machine, screen lock (untested), WiFi Connect dongles.

**Failure would be:** a permanent connection, dozens of entities, or wrong counts.

## Facts it rests on (measured on an E8, EF533M V01.18)

- Adverts stop when the machine is switched off. Longest gap while on: 19 s. Their content never changes.
- No adverts while something is connected. No characteristic supports notifications.
- Reading alerts takes under 1 s, all counts 10 to 20 s. Daily counts are not supported.
- Model and key are only in the scan response, so discovery must match the name and setup needs an active scan.

## Connection: approaches

1. **Permanent connection.** Fast updates, but blocks the app and a proxy slot. Rejected.
2. **Short connections on a schedule (chosen).** Alerts up to a minute late, the app can connect in between.
3. **Connect only on demand.** Least traffic, but "fill water" would never show by itself. Rejected.

## Coordinators

Two plain `DataUpdateCoordinator`s, like core's `lamarzocco`:

| Coordinator | Reads | When |
|---|---|---|
| `JuraStatusCoordinator` | alerts, progress | every 60 s while on; every 2 s during a drink started from HA |
| `JuraStatisticsCoordinator` | counts, maintenance | at switch-on, every 15 min while on, after a drink started from HA |

`ActiveBluetoothDataUpdateCoordinator` and `PassiveBluetoothDataUpdateCoordinator` do not fit: they are driven by
advert *changes*, and Home Assistant drops adverts whose content is unchanged. After the first one, they would never
poll again.

A small `JuraConnection` owns the BLE device lookup, connecting, disconnecting and one lock, so polls and brewing never
overlap. Presence comes from `bluetooth.async_register_advertisement_callback`, which also reports unchanged adverts:
on at the first advert, off after 90 s without adverts or connection. Both schedules pause while the machine is off.
Requires Home Assistant 2026.12 or newer (checked against 2026.12.3).

## Entities

| Entity | Default | Notes |
|---|---|---|
| `binary_sensor` Power | on | from adverts, always available |
| `sensor` Status | on | one enum, see below |
| `sensor` Total drinks | on | `total_increasing`, for utility meters |
| `sensor` Cleaning remaining | on | %, diagnostic |
| `sensor` Filter remaining | on | %, diagnostic |
| `sensor` Descaling remaining | on | %, diagnostic, only created if the machine reports it |
| `button` Switch off | on | |
| `sensor` count per drink | **off** | one per drink the model supports |

Status values, most urgent first: `fill_water`, `empty_grounds`, `empty_tray`, `insert_tray`, `no_beans`,
`needs_attention` (any other blocking alert), `starting`, `brewing`, `done`, `ready`. If several alerts are active the
most urgent one is shown. Brewing values appear only for drinks started from Home Assistant.

While the machine is off, counts and percentages keep their last value (also across restarts); Status is unavailable.

Left out on purpose: a sensor per alert, maintenance counters, a connection switch, brew dropdowns and sliders.

## Action `jura.brew`

Fields: `device_id`, `product`, and optional `strength`, `water`, `milk`, `milk_break`, `temperature`. Omitted fields use the
machine's defaults. Registered in `async_setup`. Unsupported drinks or values raise `ServiceValidationError` before
connecting; a machine that is off or blocked raises `HomeAssistantError` with the reason. Returns once the machine accepts
the drink; the connection stays open until it is done.

## Setup

Discovery by name `TT214H*`; manual setup from discovered devices. The flow reads the advert, checks the model is supported,
asks for the PIN if one is set, and tests the connection. Stored: address, article number, PIN. A rejected PIN starts
reauthentication. The article number lets it connect later without a scan response.

## Quality

Typed `runtime_data`, translated entities, exceptions and icons, diagnostics with address, serial and PIN redacted,
`PARALLEL_UPDATES`, strict mypy, tests for every flow and platform. Tracked in `quality_scale.yaml`.

## Migration

Same `jura` domain, so the old integration must be removed before installing. The three coffee utility meters get the new
total as their source. Needs py-jura PR #5 merged and released.

## Left to the builder

File split within the usual platform layout, exact retry and debounce values, wording of translations.

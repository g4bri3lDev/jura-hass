# JURA for Home Assistant

Shows whether your JURA coffee machine is on, what it needs and how much it has made, and makes drinks from automations. It works locally over Bluetooth.

It connects only for about 10 seconds a minute, and only while the machine is on. The J.O.E. app can connect in between, and no Bluetooth proxy slot stays occupied.

## Requirements

- A JURA machine with a **Smart Connect** Bluetooth dongle (named `TT214H BlueFrog`). WiFi Connect is not supported.
- Home Assistant 2026.12 or newer.
- A Bluetooth adapter or an ESPHome Bluetooth proxy near the machine, with a free connection slot.

Only the JURA E8 (EF533) has been tested. The other models known to [py-jura](https://github.com/g4bri3lDev/py-jura#supported-machines) should work.

## Installation

1. If another integration with the domain `jura` is installed, remove its device and the integration first.
2. Under **Settings → Marketplace**, add this repository as a custom repository of the type *Integration* and install it, or use this button:

   [![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=g4bri3lDev&repository=jura-hass&category=integration)

3. Restart Home Assistant.
4. Switch the machine on and close the J.O.E. app. The machine appears under **Settings → Devices & services**. If not, choose **Add integration → JURA**.

If a PIN is set on the machine, Home Assistant asks for it.

To remove it, delete the machine under **Settings → Devices & services → JURA**, then remove the integration in the Marketplace and restart.

## Entities

| Entity | Description |
|---|---|
| Power | Whether the machine is on |
| Status | Ready, starting, brewing, done, or what it needs: fill water, empty grounds, empty tray, insert tray, no beans, needs attention. The most urgent one is shown. |
| Total drinks | All drinks ever made. Use it as the source of utility meters for daily or weekly counts. |
| Cleaning, filter and descaling remaining | How much is left until maintenance is due. Descaling appears only if the machine reports it. |
| Switch off | Switches the machine off. Bluetooth offers no way to switch it on. |
| One count per drink | Disabled by default |

Counts and percentages keep their last value while the machine is off.

## Making drinks

```yaml
action: jura.brew
data:
  device_id: YOUR_MACHINE
  product: cappuccino
  strength: 6
  water: 60
  milk: 14
  temperature: high
```

Everything except the machine and the drink is optional. Water is in ml. Milk and milk break are in seconds, as on the machine. Values your model does not support are rejected before anything is sent.

The action finishes when the machine accepts the drink. It fails if the machine is off or needs attention first. **Make sure a cup is in place.**

A dashboard button:

```yaml
type: button
name: Espresso
icon: mdi:coffee
tap_action:
  action: perform-action
  perform_action: jura.brew
  data:
    device_id: YOUR_MACHINE
    product: espresso
```

A reminder to fill the water tank:

```yaml
triggers:
  - trigger: state
    entity_id: sensor.e8_status
    to: fill_water
actions:
  - action: notify.notify
    data:
      message: The coffee machine needs water.
```

## How it updates

- **Power** comes from the machine's Bluetooth adverts, without connecting. It turns off 90 seconds after the last advert.
- **Status** is read once a minute while the machine is on, and every 2 seconds during a drink started from Home Assistant. Each reading takes about 10 seconds, because the machine needs that long after a connection to report its status.
- **Counts and maintenance** are read at switch-on, every 15 minutes and after a drink started from Home Assistant.

## Known limitations

- Status can be up to a minute late. The machine cannot send updates by itself.
- While the J.O.E. app is connected, Home Assistant cannot reach the machine and shows it as off.
- The machine does not report daily counts reliably; use a utility meter.
- Machines with a separate milk foam setting do not get a milk foam amount yet.
- PIN support follows the J.O.E. app but has not been tested on a machine with a PIN.

## Troubleshooting

- **The machine is not found:** switch it on, close the J.O.E. app on every phone, and move a Bluetooth proxy closer.
- **Power is on but Status is unavailable:** the signal may be too weak to connect, or all connection slots are in use.
- For bug reports, attach the diagnostics from the device page. They contain no address, PIN or serial number.

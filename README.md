# Becker for Home Assistant

<p align="center"><img src="custom_components/becker/brand/logo.png" alt="Becker for Home Assistant" width="512"></p>

[![CI](https://github.com/holsteiner-kiel/hass-becker-component-plus-pybecker/actions/workflows/ci.yml/badge.svg)](https://github.com/holsteiner-kiel/hass-becker-component-plus-pybecker/actions/workflows/ci.yml)
[![Validate](https://github.com/holsteiner-kiel/hass-becker-component-plus-pybecker/actions/workflows/validate.yml/badge.svg)](https://github.com/holsteiner-kiel/hass-becker-component-plus-pybecker/actions/workflows/validate.yml)
[![Release](https://img.shields.io/github/v/release/holsteiner-kiel/hass-becker-component-plus-pybecker)](https://github.com/holsteiner-kiel/hass-becker-component-plus-pybecker/releases)

A maintained Home Assistant integration for controlling **Becker Centronic RF covers** with a Becker Centronic USB stick.

This fork focuses on current Home Assistant releases, UI-first configuration, reliable RF communication and safe handling of Becker rolling-code state. It supports Becker roller shutters, blinds and sun protection as well as compatible Roto roof windows using RF remotes.

Supported Centronic USB stick order numbers include **4035 200 041 0** and **4035 000 041 0**.

## Highlights

- UI setup for local USB and serial-to-TCP connections
- Cover subentries with pairing directly from Home Assistant
- Open, close, stop, position and tilt/intermediate controls
- Position tracking by travel time, template or physical remote commands
- Remote button presses exposed as Home Assistant event entities
- Rolling-code-safe JSON and SQLite backup/import tools
- Automatic reconnect after transient USB or network failures
- Serialized database access and RF command handling
- Configurable RF queue/retry behavior
- Automated regression tests against current Home Assistant releases
- Native diagnostics, repair issues and UI reconfiguration
- Diagnostic connectivity sensor with live availability updates

> **Important:** Becker uses rolling codes. Keep a current backup of the integration state before migrating Home Assistant or restoring a database. The integration rejects imports that would move known rolling-code state backwards.

The project builds on the original work by [ole](https://github.com/ole1986), [Nicolas Berthel](https://github.com/nicolasberthel) and later contributors.

The bundled `pybecker/` code is based on Nicolas Berthel's **pybecker 1.1.0** and is maintained as an embedded fork for this Home Assistant integration. The original Centronic RF frame generation and rolling-code format are retained, while this fork adds Home Assistant-specific reliability improvements such as asynchronous command handling, serialized database access, reconnect and retry behavior, runtime availability reporting, diagnostics, and safe state import/export.

<!-- ha-marketplace:exclude-start -->
## Installation

### Marketplace (Home Assistant 2026.11 or newer) or HACS

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=holsteiner-kiel&repository=hass-becker-component-plus-pybecker&category=integration)

1. Use the button above. It opens the Marketplace, or HACS on Home Assistant before 2026.11. You can also add `https://github.com/holsteiner-kiel/hass-becker-component-plus-pybecker` there by hand, with type **Integration**.
2. Install **Becker Centronic**.
3. Restart Home Assistant if you are asked to.
4. Go to **Settings → Devices & services → Add integration** and search for **Becker**.

### Manual installation

Copy the folder `custom_components/becker` to `/config/custom_components/becker`, restart Home Assistant, then add **Becker** from **Settings → Devices & services**.
<!-- ha-marketplace:exclude-end -->

## Supported hardware

The integration is designed for Becker Centronic RF installations controlled through a Becker Centronic USB stick.

Known USB stick order numbers:

- **4035 200 041 0**
- **4035 000 041 0**

Supported end devices include Becker Centronic roller shutters, blinds and sun-protection receivers that can be paired with the USB stick. Compatible Roto roof-window installations using Becker RF remotes are also known to work.

The integration can connect to the stick either locally over USB/serial or over a serial-to-TCP bridge such as ser2net.

## How state is updated

Becker Centronic is primarily a one-way RF system: the cover normally does not report its physical position back to Home Assistant.

Home Assistant therefore updates cover state from one or more of these sources:

- commands sent by Home Assistant;
- configured travel times, which are used to estimate position while a cover moves;
- received commands from configured physical Becker remotes;
- an optional position template backed by another Home Assistant entity.

The **Connection** diagnostic binary sensor reflects live communicator availability. Received physical-remote packets are also exposed through the **Remote** event entity and the `becker_remote_packet_received` event.

## Example use cases

Typical uses include:

- controlling existing Becker shutters and blinds from Home Assistant without replacing the motors or receivers;
- keeping Home Assistant position estimates in sync when wall or hand-held Becker remotes are used;
- using a roof-window or rain sensor as an external source for position state;
- reacting to Becker remote button presses in Home Assistant automations;
- connecting the USB stick through a serial-to-TCP bridge when Home Assistant is hosted away from the stick.

### Automation example: react to a Becker remote

The integration fires `becker_remote_packet_received` whenever it receives a supported remote packet. The following example reacts to the UP button of a specific remote/channel:

```yaml
automation:
  - alias: "Becker remote - hallway light"
    triggers:
      - trigger: event
        event_type: becker_remote_packet_received
        event_data:
          unit: "12345"
          channel: "2"
          command: "up"
    actions:
      - action: light.toggle
        target:
          entity_id: light.hallway
```

Use the **Remote** event entity or debug logging to determine the remote ID and channel for your installation.

## Known limitations

- Becker Centronic covers do not provide native position feedback. Position control is estimated from travel time unless an external position template is configured.
- A roof window with its own rain sensor can close, or refuse to open, without Home Assistant noticing. Home Assistant then shows the position it calculated from the last command, not the real one. An external window contact can correct this, see [Position by value template](#position-by-value-template).
- RF commands use rolling-code counters stored in Home Assistant. Restoring an older database or state export can desynchronize a receiver, so rollback protection is deliberately enforced.
- Only sticks that identify as `2638:0013` with "Centronic" in their name are discovered automatically; select the serial port of any other stick during setup.
- The serial port is opened exclusively, so no other program or integration can use the stick at the same time.
- Home Assistant 2026.6 or newer is required.
- Pairing still requires the target Becker receiver to be placed into its learn/pairing mode.
- Network connections require a transparent serial-to-TCP bridge; the integration does not configure or manage that bridge.
- Legacy YAML configuration is supported for migration but is deprecated in favor of UI configuration.

## Removal

To remove the integration, go to **Settings → Devices & services → Becker**, open the integration menu and choose **Delete**.

Removing the Home Assistant config entry does not unpair the physical Becker receiver from the Centronic USB stick. If you also want to change the receiver's paired transmitters, follow the Becker receiver/remote instructions before deleting your Home Assistant state.

Before deleting or migrating an installation, export the Becker state or database if you may need the rolling-code state again later.

## Configuration via the UI (recommended)
Since version 0.4.0 the integration is set up in the Home Assistant UI. A Centronic
stick plugged into the Home Assistant host is usually discovered automatically; you
only have to confirm it. Otherwise:

1. Go to **Settings** → **Devices & services** → **Add integration** and search for **Becker**.
2. Choose the connection type:
   - **Serial port (USB stick)**: select the serial port of the Centronic USB stick.
   - **Network (serial-to-TCP bridge)**: enter host and port of your bridge (for example ser2net, default port 5000).
3. Add your covers to the created entry with **Add cover**. Each cover can be
   reconfigured later (name, travel times, tilt, remote IDs, position template)
   without removing it.
4. While adding a cover you can pair it straight away: put the shutter receiver
   into learn mode, then leave **Send pairing signal now** enabled. You can also
   pair (or re-pair) any time later with the **Pair** button on the cover's
   device page - no need for the `becker.pair` service.

An existing YAML configuration (see below) is imported automatically on the
next restart. After the import, remove the `becker` cover platform from your
`configuration.yaml` - a repair issue will remind you. YAML configuration is
deprecated and will be removed in a future release.

## Remote presses as events

The integration exposes a **Remote** event entity per stick (on the Centronic
stick device). Every RF packet the stick receives from a physical Becker remote
fires an event on it: the button is the event type (`up`, `down`, `halt`,
`release`, the two intermediate variants, or `unknown`), and the sending
remote's `unit_id` and `channel` are event attributes.

Use it as an automation trigger — trigger on the entity and filter by
`unit_id`/`channel` to react to a specific wall remote — or just watch it to see
which remotes the stick is hearing (handy for discovering a remote's id). It
works for any remote in range, including ones not configured as covers.

## Communication settings

Open **Settings → Devices & Services → Becker → Configure → Communication** to tune the RF command queue and retry behavior.

The defaults are intended for normal installations. Increasing the queue size can help when many commands are issued in a short burst. Retry count and delay control how temporary queue saturation is handled.

The communicator also survives transient USB disconnects. When the USB stick reappears, the serial connection is rebuilt automatically. A command that was already dequeued when a transient write failure occurs is kept pending and retried after reconnect instead of being silently dropped.

## Import / Export the shutter database

The stick's rolling-code counters live in a SQLite database **on the Home
Assistant host** (`centronic-stick.db` in your config folder), not on the USB
stick itself — so swapping only the physical stick already keeps your pairings.
Import/export is for moving that state between Home Assistant installs, taking
backups, or repairing a desynced increment.

Open **Settings → Devices & Services → Becker → Configure**:

- **Export state (JSON)** — download a small, human-readable `becker_state.json`
  (the increment counter and paired flag for each unit), or copy it from the box.
- **Import state (JSON)** — upload a `becker_state.json`. The current state is
  backed up to `becker_db_backup_<timestamp>.json` first, then applied.
- **Export database file** — download an exact copy of `centronic-stick.db`.
- **Import database file** — upload a `centronic-stick.db`. The current file is
  backed up to `becker_db_backup_<timestamp>.db`, then swapped in and the
  integration reloads.

> Because Becker uses a rolling code, the imported increment must be at or ahead
> of what each receiver last saw. Export right before moving, and don't keep
> operating covers from the old install afterwards. Since version 0.4.2, imports
> that would move a stored rolling-code counter backwards (or mark an already
> configured unit as unconfigured) are rejected automatically. Since version
> 0.4.3, imports are also serialized with live RF commands so a cover command
> cannot update a rolling-code counter while an import is being applied.
> Since version 0.4.4, access to each live SQLite connection is also serialized
> across Home Assistant's event loop and executor threads.
> Since version 0.4.5, the setup flow performs a strict connection check while
> runtime connections retain automatic reconnect behavior.
> Since version 0.4.6, potentially blocking RF queue writes are offloaded from
> Home Assistant's asyncio event loop while preserving command order.

## Basic configuration (YAML, deprecated)
```yaml
cover:
  - platform: becker
    covers:
      # Use unique names for each cover like kitchen, bedroom or living_room
      kitchen:
        friendly_name: "Kitchen Cover"
        # Becker Centronic USB stick provides up to five units (1-5) with up to seven (1-7) channels
        # Unit 1 - Channel 1
        channel: "1"
      bedroom:
        friendly_name: "Bedroom Cover"
        # Unit 1 - Channel 2
        channel: "2"
      living_room:
        friendly_name: "Living room Cover"
        # Use Unit 2 - Channel 1
        channel: "2:1"
```
Note: The channel needs to be a string!

## Platform configuration
If you use the Becker integration with the ***Home Assistant Operating System***, 
the default device path for the USB Stick should work. The default path is:  
`/dev/serial/by-id/usb-BECKER-ANTRIEBE_GmbH_CDC_RS232_v125_Centronic-if00`  
If you run Home Assistant within a Virtual Machine or a Docker container, it 
might be useful use a different device path.  
Note: The serial port is opened using 
[serialx](https://puddly.github.io/serialx/), the serial library of Home Assistant.
Therefore connections e.g.  over a TCP/IP socket are supported as well.

The Becker integration uses a database file `centronic-stick.db` located in the 
Home Assistant configuration folder to store an incremental number for each unit.
You can change the filename if needed. If the database file gets lost it will be
restored on startup automatically. In case any cover does not respond press the STOP 
button several times.
```yaml
cover:
  - platform: becker
    device: "/dev/my-becker-centronic-usb"
    filename: "my-centronic-stick.db"
```

## Position by Travel Time
There is no feedback from the covers available! In order to track the position of
the cover, it is recommended to add the travel time for each cover. Determine the
movement time in ***seconds*** for each cover from closed to open position. To
improve the precision, add the movement time from open to closed position as well.  
This will also enable the ability to set the cover position from Home Assistant user 
interface or through the service `cover.set_cover_position`.
```yaml
cover:
  - platform: becker
    covers:
      living_room:
        friendly_name: "Living room Cover"
        channel: "2:1"
        # The travel time for direction up is sufficient if travel time for up and down are equal
        travelling_time_up: 30
        # Optional travel time for direction down
        travelling_time_down: 26.5
```

## Position by value template
In some cases it might be useful to add a value template to determine the position
of your cover. For example for a roof window with rain sensor. In case of rain, 
the roof window will close, but you cannot determine this without an additional 
sensor.  
Every time the template generates a new result, the position of the cover is overwritten 
by the result of the template.  
The following results are valid:
- any number between `0` and `100` where `0` is `closed` and `100` is `open`
- logic values where
  - `'closed'`, `'false'`, `False` are `closed`
  - `'open'`, `'true'`, `True` are `open`
- unknown values `'unknown'`, `'unavailable'`, `'none'`, `None`  
The unknown values are useful to set the position only to confirm one specific 
position, like closed in the example below. For any other values the position 
will not changed. This allows to use the value template in conjunction with the position 
by travel time.
```yaml
cover:
  - platform: becker
    covers:
      roof_window:
        friendly_name: "Roof window"
        channel: "3:1"
        travelling_time_up: 15
        # Set position to closed (0) if sensor.roof_window is closed, otherwise keep value
        value_template: "{{ 0 if is_state('sensor.roof_window', 'closed') else None }}"
```

## Position tracking for cover commands from Becker remotes
Usually there is at least one remote, the master remote, used to control the cover.
The remote communicates directly with the cover. It is possible to receive and track 
all remote commands within home assistant. Therefore the position of the cover
is updated whenever a remote command is received.  
In order to determine the remote ID, it es necessary to enable debug log messages
(see troubleshooting). The debug message will look as follows:  
`... DEBUG ... \[custom_components.becker.pybecker.becker_helper]` Received packet: 
unit_id: `12345`, channel: `2`, command: HALT, argument: 0, packet: ...
```yaml
cover:
  - platform: becker
    covers:
      living_room:
        friendly_name: "Living room Cover"
        channel: "2:1"
        travelling_time_up: 30
        travelling_time_down: 26.5
        # The remote ID consists of the unit_id and the channel separated by a colon
        # Multiple ID's separated by comma are possible
        remote_id: "12345:2"
```

## Intermediate cover position
Becker covers supports two intermediate positions. One when opening the cover 
and one when closing the cover. Please see the manual of your cover to see how
to program these intermediate positions in your cover.  
Your cover will travel to the corresponding intermediate position if your double
tab the UP or DOWN button on your remote.  
The default intermediate positions in the Becker integration are `25` for UP 
direction and `75` for DOWN direction, where `0` is `closed` and `100` is `open`.
This behavior is imitated by the Becker integration in Home Assistant. To imitate
the cover movement properly in Home Assistant it is required to set the positions properly.  
You can calculate the `intermediate_position_up`. You need to measure the runtime from 
closed position to the intermediate position in direction UP (double tap UP 
on your remote). Divide the measured time by the `travelling_time_up` and 
multiply the result by `100`.  
You can do the same for the `intermediate_position_down`. Measure the runtime from 
open position to the intermediate position in direction DOWN (double tap DOWN on 
your remote). Divide the measured time by the `travelling_time_down`, multiply 
the result by `100` and subtract it from `100`.
```yaml
  - platform: becker
    covers:
      kitchen:
        friendly_name: "Kitchen Cover"
        channel: "1"
        intermediate_position_up: 70
        intermediate_position_down: 40
```
If you have not programmed any intermediate positions in your cover, you should 
disable the intermediate cover position.
```yaml
  - platform: becker
    covers:
      kitchen:
        friendly_name: "Kitchen Cover"
        channel: "1"
        intermediate_position: off
```

## Tilt intermediate
The Becker integration provide the ability to control the intermediate position from 
Home Assistant user interface. Therefore the tilt functionality of Home Assistant is used 
to issue the commands to drive to intermediate positions.
If you don't want to control the intermediate positions from Home Assistant, you can 
disable the tilt functionality for each cover.  
This will also disable the service `cover.close_cover_tilt` and `cover.open_cover_tilt`.
```yaml
  - platform: becker
    covers:
      kitchen:
        friendly_name: "Kitchen Cover"
        channel: "1"
        tilt_intermediate: off
```
Note: You still need to set the intermediate cover position appropriately!

## Tilt blind
The Becker integration provides support for blinds. The Becker blinds allow to control
their tilt position by short press of the UP or DOWN button on their master remote. 
A long press of the UP or DOWN button fully open or closes the blinds.  
To control the tilt position of your blind and for proper tracking of your blind position, 
you need to enable `tilt_blind`. This changes the tilt functionality of Home Assistant 
from intermediate position to tilt blind. The default tilt time is 0.3 seconds. 
This time can be adapted to your needs.
```yaml
  - platform: becker
    covers:
      Living_room_blind:
        friendly_name: "Living room blind"
        channel: "2:2"
        tilt_blind: on
        tilt_time_blind: 0.5
```

# Pairing the Becker USB Stick with your covers
To use your cover in HA you need to pair it first with the Becker USB stick. The
pairing is always between your remote and the shutter. The shutter will react on 
the commands of all paired remotes.  
Usually you already have programmed your original remote as the master remote. It 
is not recommended to program the USB stick as the master remote! The USB stick is 
like an additional remote. Therefore the pairing procedure for the USB stick is 
the same as with additional remotes. Please refer to you manual for more details.  

You have to put your shutter in pairing mode before. This is done by pressing the 
program button of your master remote until you hear a "clac" noise

To pair your shutter run the service becker.pair once (see HA Developer Tools -> Services).
The shutter will confirm the successful pair with a single "clac" noise followed by a double "clac" noise.

Example data for service becker.pair:

```yaml
service: becker.pair
data:
  # Example data to pair your cover with USB stick unit 1 - channel 1
  channel: 1
  unit: 1
```

# Events for Remote Commands
In addition to processing remote commands to update cover states, the
integration also fires explicit events of type
`becker_remote_packet_received` for each command it receives from a remote.
Those events can be used to trigger automations when remote buttons are pressed
or for other custom purposes.

Each event contains data about the remote unit, channel and the command
that has been received, for instance:

```yaml
event_type: becker_remote_packet_received
data:
  unit: "12345"
  channel: "1"
  command: "up"
```

# Units and Channels
The USB stick acts like a remote control
The remote control protocol is able to access up to 7 devices like shutters, these are addressed as "channels" (1-7). There's also a broadcast channel (15) which addresses all of the devices at the same time. With this you are able to send a "UP" or "DOWN" command to all the covers at the same time.

Units are used for devices like shutters. Also, remote controls get an own unit id.
The software is able to "emulate" up to 5 remote controls, named "units".
For these units 1-5, the stick is configured internally to use unit numbers 1737b, 1737c, 1737d, 1737e and 1737f.
You can also see these unit id's in the database.
If you leave out the unit number, the unit number 1 will be used, so the USB stick uses 1737b as a unit id.
I think that's all the magic behind the Becker protocol.

# Troubleshooting
If you have any trouble follow these steps:
- Restart Home Assistant after you have plugged in the USB stick
- Enable debug log for becker.  
Add the following lines to your configuration.yaml to enable debug log:

```yaml
logger:
  default: info
  logs:
    # This must correspond to the folder name of your /config/custom_components/becker folder
    custom_components.becker: debug
```

You can also change the log configuration dynamically by calling the `logger.set_level` service. 
This method allows you to enable debug logging only for a limited time:

```yaml
service: logger.set_level
data:
  custom_components.becker: debug
```

All messages are logged to the home-assistant.log file in your config folder.  
It is also helpful to find out the Remote ID of your Becker Remote. The message 
will be something like below every time you press a key on your Remote:  
`... DEBUG ... \[custom_components.becker.pybecker.becker_helper]` Received packet: 
unit_id: `12345`, channel: `2`, command: HALT, argument: 0, packet: ...

In case of any errors related to the Becker integration try to fix them.  
If you require additional help have a look at the 
[Home Assistant Community](https://community.home-assistant.io). There is already one thread about the 
Becker integration: 
[Integrating Becker Motors](https://community.home-assistant.io/t/integrating-becker-motors-in-to-hassio/151705)
Another way is to open a new issue on 
[GitHub](https://github.com/holsteiner-kiel/hass-becker-component-plus-pybecker/issues).

To disable debug log for becker set the level back from `debug` to `info`.

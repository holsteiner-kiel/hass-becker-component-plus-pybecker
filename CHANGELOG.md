# Changelog

## 0.9.1

- Keep existing covers when updating directly from the YAML setup of 0.3.x. With 0.9.0 they came back as new entities with `_2` in the entity ID
- README: the integration is now part of the Home Assistant Marketplace catalog

## 0.9.0

Addresses the review for the Home Assistant Marketplace catalog. RF frames, the
`centronic-stick.db` file and entity IDs are unchanged.

- Run all database access outside the event loop, so a slow SD card no longer stalls Home Assistant with every command. The rolling-code counter is still saved before a command is queued, also if the command is cancelled
- Commands of several sticks that share one database file wait for each other, so they cannot use the same rolling code
- Handle uploaded files for the import completely outside the event loop
- Covers and pair buttons of a second stick can use the same channel as those of the first. The unique IDs now contain the config entry; existing entities are migrated and keep their entity IDs, names and settings
- Require Home Assistant 2026.8: 0.8.0 and 0.8.1 already failed to load covers and buttons on 2026.6 and 2026.7

## 0.8.1

Prepares the integration for the Home Assistant Marketplace catalog. Commands,
entity IDs, unique IDs and the `centronic-stick.db` file are unchanged.

- Move the integration to `custom_components/becker/`, the standard repository layout
- Declare categories and connectivity, so the Home Assistant Marketplace can filter on them
- Test against Home Assistant 2026.12 with the official `pytest-homeassistant` package
- Run the Marketplace validation without ignored checks
- Keep the order of the IDs in the `remote_id` attribute stable; it could change with every restart
- README: name roller shutters and Roto roof windows as compatible devices, and correct how to calculate `intermediate_position_down`

## 0.8.0

Moves the serial connection to `serialx`, the serial library Home Assistant
itself uses. Entity IDs, unique IDs, the `centronic-stick.db` file, RF frames
and the YAML import are unchanged.

- Replace `pyserial` with `serialx`
- Fix reconfiguring an entry without changing its port: the port is opened exclusively, so testing it while the integration was using it failed with "cannot connect"
- Support serial ports of ESPHome devices, which the port selector already offered
- Discover the Centronic USB stick (`2638:0013`) automatically
- Handle received remote commands without the former delay of up to 0.1 seconds
- Try to reopen a lost connection once per second instead of ten times, with matching log output
- Detect a network bridge that disappears without closing the connection within about a minute (TCP keepalive)
- Reload only once after reconfiguring, and stop using device info access that Home Assistant 2027.12 removes
- Report unsupported port URLs as a connection error instead of an unknown error
- Keep URL parameters such as ESPHome keys out of the entry title
- Require Home Assistant 2026.6: older versions lack the port selector or ship a `serialx` that does not detect an unplugged stick
- The pySerial-only URL schemes `spy://`, `loop://`, `hwgrep://` and `alt://` are no longer supported; `socket://` and `rfc2217://` still work

## 0.7.2

A bug-fix and HACS-readiness release. Entity IDs, unique IDs, the
`centronic-stick.db` file and the YAML import are unchanged.

- Fix a scheduled partial-move stop halting a later open/close/stop or remote command
- Persist the rolling-code counter before queueing RF packets, so a failed send can never cause counter reuse
- Trim the receive buffer to a possible partial frame, so line noise cannot grow it without bound
- Release the stick and communicator thread when setup fails after the connection was opened
- Report the real unit id in the `log_units` service when lower units are unconfigured; unknown unit codes from an imported database are logged and skipped
- Add HACS and hassfest validation; manifest keys in the order hassfest requires
- Declare the `file_upload` dependency used by the database import step of the config flow
- Drop the `pyserial` requirement: Home Assistant ships it itself and hassfest rejects it in custom integrations

## 0.6.1

A connectivity visibility and availability refresh release.

- Add a diagnostic connectivity binary sensor on the Centronic stick device
- Update the connectivity sensor immediately when the communicator goes offline or recovers
- Refresh cover, pair-button and remote-event availability immediately on connection changes
- Log one warning when the Becker connection becomes unavailable and one info message when it is restored
- Keep repeated low-level reconnect attempts at debug level to avoid warning-log spam
- Keep queue, retry and RF packet details in diagnostics instead of adding noisy entities

## 0.6.0

A Home Assistant UX and resilience milestone.

### Highlights

- Add config-entry reconfiguration for switching or updating serial and network connections
- Validate replacement connections before saving and reload the existing entry in place
- Preserve existing config-entry identity while changing connection details
- Add actionable Home Assistant Repair issues for unavailable connections and invalid database paths
- Automatically clear setup Repair issues after a successful setup
- Mark cover, pair-button and remote-event entities unavailable when the communicator cannot currently accept RF work
- Keep RF command generation, rolling-code handling and database state semantics unchanged

## 0.5.3

A diagnostics hardening release.

- Keep Home Assistant diagnostics downloadable when database inspection fails
- Keep diagnostics downloadable when communicator status inspection fails
- Report only exception types for failed diagnostics sections, not sensitive exception text
- Mark database and communication diagnostic sections explicitly as available or unavailable

## 0.5.2

A diagnostics and supportability release.

- Add native Home Assistant config-entry diagnostics
- Report privacy-safe connection, thread, RF queue and retry status
- Report configured cover/channel and database-unit counts without exposing rolling codes
- Keep device addresses, database paths, remote IDs and rolling-code state out of diagnostics
- Let Home Assistant fully control logging configuration

## 0.5.1

A small logging and diagnostics polish release.

- Use configured cover names in movement debug logs instead of Home Assistant's entity-name placeholder
- Make movement start/stop messages shorter and easier to scan
- Remove per-second Home Assistant state-refresh callback noise while preserving live position updates
- Keep RF communication and meaningful movement diagnostics available at debug level

## 0.5.0

A modernization and reliability milestone for the maintained Becker Home Assistant integration.

### Highlights

- Modern Home Assistant UI configuration with config entries and cover subentries
- Serial USB and serial-to-TCP connection setup
- In-UI pairing and re-pairing
- Remote-control button presses exposed as event entities
- Rolling-code-safe JSON and SQLite export/import with automatic backups
- Protection against stale rolling-code imports and configured-state rollback
- Serialized imports, RF commands and SQLite access
- Resilient USB/network reconnect behavior
- Strict setup-time connection validation
- RF queue backpressure and retry handling
- Blocking RF queue writes moved off Home Assistant's asyncio event loop
- Live cover position tracking improvements
- Automated CI and regression test coverage against current Home Assistant releases
- Explicit service targeting for installations with multiple Becker config entries
- Safer database-path validation
- Refreshed project documentation and branding

### Compatibility

The integration remains compatible with existing centronic-stick.db state. Because Becker uses rolling codes, always keep a current state backup before migrating or restoring an installation.

## 0.4.x

The 0.4.x series introduced the initial maintained-fork modernization work that is consolidated in 0.5.0, including UI configuration, database import/export, reconnect hardening, rolling-code protection, SQLite serialization and event-loop hardening.

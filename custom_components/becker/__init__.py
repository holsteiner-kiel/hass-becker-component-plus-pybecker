"""The becker component."""

import codecs
import logging
import os
from functools import partial

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_DEVICE, CONF_FILENAME, Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ConfigEntryError, ConfigEntryNotReady, HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import dispatcher_send
from homeassistant.helpers.typing import ConfigType

from .const import (
    COMMANDS,
    CONF_CHANNEL,
    CONF_COMMAND_RETRY_DELAY,
    CONF_COMMAND_RETRY_MAX,
    CONF_ENTRY_ID,
    CONF_QUEUE_SIZE,
    CONF_UNIT,
    DEFAULT_COMMAND_RETRY_DELAY,
    DEFAULT_COMMAND_RETRY_MAX,
    DEFAULT_QUEUE_SIZE,
    DOMAIN,
    MANUFACTURER,
    PLATFORMS,
    RECEIVE_MESSAGE,
    REMOTE_PACKET_EVENT,
    SUBENTRY_TYPE_COVER,
)
from .db_transfer import KNOWN_UNIT_CODES
from .http import BeckerDownloadView
from .pybecker.becker import Becker
from .pybecker.becker_helper import BeckerConnectionError
from .pybecker.database import FILE_PATH, SQL_DB_FILE

_LOGGER = logging.getLogger(__name__)

# The deprecated YAML configuration lives under `cover:`, not under `becker:`.
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

REPAIR_CONNECTION = "connection_unavailable"
REPAIR_DATABASE = "database_path_invalid"


def _repair_issue_id(kind: str, entry_id: str) -> str:
    """Return the issue id for one config entry."""
    return f"{kind}_{entry_id}"


def _create_repair_issue(
    hass: HomeAssistant,
    entry: ConfigEntry,
    kind: str,
    translation_key: str,
) -> None:
    """Create an actionable repair issue for a setup problem."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        _repair_issue_id(kind, entry.entry_id),
        is_fixable=False,
        is_persistent=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key=translation_key,
        translation_placeholders={"entry_title": entry.title},
    )


def _clear_setup_repairs(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Clear setup-related repair issues after a successful setup."""
    ir.async_delete_issue(
        hass, DOMAIN, _repair_issue_id(REPAIR_CONNECTION, entry.entry_id)
    )
    ir.async_delete_issue(
        hass, DOMAIN, _repair_issue_id(REPAIR_DATABASE, entry.entry_id)
    )


def _remove_stale_cover_devices(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove Becker cover devices that no longer have a config subentry."""
    device_registry = dr.async_get(hass)
    expected_identifiers = {
        (DOMAIN, f"{entry.entry_id}_{subentry.data[CONF_CHANNEL]}")
        for subentry in entry.subentries.values()
        if subentry.subentry_type == SUBENTRY_TYPE_COVER
    }
    root_identifier = (DOMAIN, entry.entry_id)

    for device in dr.async_entries_for_config_entry(
        device_registry, entry.entry_id
    ):
        becker_identifiers = {
            identifier for identifier in device.identifiers if identifier[0] == DOMAIN
        }
        if root_identifier in becker_identifiers:
            continue
        if becker_identifiers and becker_identifiers.isdisjoint(expected_identifiers):
            device_registry.async_remove_device(device.id)

type BeckerConfigEntry = ConfigEntry[Becker]

PAIR_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_CHANNEL): vol.All(int, vol.Range(min=1, max=7)),
        vol.Optional(CONF_UNIT): vol.All(int, vol.Range(min=1, max=5)),
        vol.Optional(CONF_ENTRY_ID): str,
    }
)

LOG_UNITS_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_ENTRY_ID): str,
    }
)


def signal_for_entry(entry_id: str) -> str:
    """Return the dispatcher signal carrying received packets of one stick."""
    return f"{DOMAIN}_{RECEIVE_MESSAGE}_{entry_id}"


def availability_signal_for_entry(entry_id: str) -> str:
    """Return the dispatcher signal for communicator availability changes."""
    return f"{DOMAIN}_availability_{entry_id}"


def _resolve_db_path(config_dir: str, filename: str | None) -> str:
    """Resolve the sqlite database path (blocking, run in executor)."""
    if filename is None:
        filename = SQL_DB_FILE
    if os.path.isfile(filename):
        return filename
    file = os.path.basename(filename)
    path = os.path.dirname(filename)
    if path == "":
        # file in HA config folder
        if os.path.isfile(os.path.join(config_dir, file)):
            return os.path.join(config_dir, file)
        # file in pybecker folder (legacy location, move it once)
        if os.path.isfile(os.path.join(FILE_PATH, file)):
            filename = os.path.join(config_dir, file)
            _LOGGER.debug("Move database file to %s", filename)
            os.rename(os.path.join(FILE_PATH, file), filename)
            return filename
        # create a new file in HA config folder
        _LOGGER.warning("Database file %s does not exist. Creating a new file", file)
        return os.path.join(config_dir, file)
    if not os.path.isdir(path):
        raise ValueError(
            f"Database directory {path} does not exist or is not a directory"
        )
    _LOGGER.warning("Database file %s does not exist. Creating a new file", filename)
    return filename


def _availability_callback(hass: HomeAssistant, entry_id: str) -> None:
    """Forward communicator availability changes safely onto the HA event loop."""
    hass.loop.call_soon_threadsafe(
        dispatcher_send,
        hass,
        availability_signal_for_entry(entry_id),
    )


def _dispatch_packet_on_loop(hass: HomeAssistant, entry_id: str, packet) -> None:
    """Forward a received packet from Home Assistant's event-loop thread."""
    _LOGGER.debug("Received packet for dispatcher")
    dispatcher_send(hass, signal_for_entry(entry_id), packet)

    data = {
        "unit": codecs.decode(packet.group("unit_id"), "ascii"),
        "channel": codecs.decode(packet.group("channel"), "ascii"),
    }
    command = packet.group("command") + b"0"
    command_name = [nm for nm, cmd in COMMANDS.items() if cmd == command]
    if command_name:
        data["command"] = command_name[0]
    hass.bus.fire(f"{DOMAIN}_{REMOTE_PACKET_EVENT}", data)


def _packet_callback(hass: HomeAssistant, entry_id: str, packet) -> None:
    """Forward a received RF packet safely from the communicator thread."""
    hass.loop.call_soon_threadsafe(
        _dispatch_packet_on_loop,
        hass,
        entry_id,
        packet,
    )


def _get_becker(hass: HomeAssistant, entry_id: str | None = None) -> Becker:
    """Return the Becker instance selected for a service call."""
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="no_loaded_entries",
        )

    if entry_id is not None:
        for entry in entries:
            if entry.entry_id == entry_id:
                return entry.runtime_data
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="entry_not_loaded",
            translation_placeholders={"entry_id": entry_id},
        )

    if len(entries) > 1:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="entry_id_required",
        )

    return entries[0].runtime_data


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the becker services."""

    async def handle_pair(call: ServiceCall) -> None:
        """Pair with a cover receiver."""
        channel = call.data[CONF_CHANNEL]
        unit = call.data.get(CONF_UNIT, 1)
        try:
            await _get_becker(hass, call.data.get(CONF_ENTRY_ID)).pair(
                f"{unit}:{channel}"
            )
        except BeckerConnectionError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="communication_failed",
            ) from err

    async def handle_log_units(call: ServiceCall) -> None:
        """Log all paired units."""
        units = await _get_becker(hass, call.data.get(CONF_ENTRY_ID)).list_units()
        # Only configured units are returned, so the unit id comes from the
        # fixed code order (the database rows are created in that order).
        _LOGGER.info("Configured Becker centronic units:")
        for row in units:
            unit_code, increment = row[0:2]
            if unit_code not in KNOWN_UNIT_CODES:
                _LOGGER.warning("Unknown unit code %s, increment %d", unit_code, increment)
                continue
            unit_id = KNOWN_UNIT_CODES.index(unit_code) + 1
            _LOGGER.info(
                "Unit id %d, unit code %s, increment %d", unit_id, unit_code, increment
            )

    hass.services.async_register(DOMAIN, "pair", handle_pair, PAIR_SCHEMA)
    hass.services.async_register(
        DOMAIN, "log_units", handle_log_units, LOG_UNITS_SCHEMA
    )
    hass.http.register_view(BeckerDownloadView())
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: BeckerConfigEntry) -> bool:
    """Migrate an old config entry."""
    if entry.version > 1:
        # Created by a newer, incompatible version
        return False

    if entry.minor_version < 2:
        # Cover and button unique IDs were only the channel, so the covers of
        # a second stick on the same channel were rejected as duplicates.
        prefix = f"{entry.entry_id}_"

        @callback
        def _add_entry_id(entity: er.RegistryEntry) -> dict[str, str] | None:
            if entity.domain not in (
                Platform.COVER,
                Platform.BUTTON,
            ) or entity.unique_id.startswith(prefix):
                return None
            return {"new_unique_id": f"{prefix}{entity.unique_id}"}

        await er.async_migrate_entries(hass, entry.entry_id, _add_entry_id)
        hass.config_entries.async_update_entry(entry, minor_version=2)
        _LOGGER.debug("Migrated entry %s to version 1.2", entry.entry_id)

    return True


async def async_setup_entry(hass: HomeAssistant, entry: BeckerConfigEntry) -> bool:
    """Set up a Becker Centronic stick from a config entry."""
    try:
        filename = await hass.async_add_executor_job(
            _resolve_db_path, hass.config.config_dir, entry.data.get(CONF_FILENAME)
        )
    except ValueError as err:
        _create_repair_issue(
            hass, entry, REPAIR_DATABASE, "database_path_invalid"
        )
        raise ConfigEntryError(
            f"Invalid Becker database path: {err}"
        ) from err
    _LOGGER.debug("Using database file %s", filename)

    try:
        becker = await hass.async_add_executor_job(
            partial(
                Becker,
                device_name=entry.data[CONF_DEVICE],
                init_dummy=False,
                db_filename=filename,
                callback=partial(_packet_callback, hass, entry.entry_id),
                availability_callback=partial(
                    _availability_callback,
                    hass,
                    entry.entry_id,
                ),
                queue_size=entry.options.get(CONF_QUEUE_SIZE, DEFAULT_QUEUE_SIZE),
                retry_max=entry.options.get(
                    CONF_COMMAND_RETRY_MAX, DEFAULT_COMMAND_RETRY_MAX
                ),
                retry_delay=entry.options.get(
                    CONF_COMMAND_RETRY_DELAY, DEFAULT_COMMAND_RETRY_DELAY
                ),
            )
        )
    except BeckerConnectionError as err:
        _create_repair_issue(
            hass, entry, REPAIR_CONNECTION, "connection_unavailable"
        )
        raise ConfigEntryNotReady(
            f"Could not connect to Becker stick on {entry.data[CONF_DEVICE]}: {err}"
        ) from err
    entry.runtime_data = becker
    try:
        await _async_finish_setup(hass, entry, becker)
    except BaseException:
        # Setup failed after the stick was opened: stop the communicator
        # thread and release the port so a retry can open it again.
        await hass.async_add_executor_job(becker.close)
        raise
    return True


async def _async_finish_setup(
    hass: HomeAssistant, entry: BeckerConfigEntry, becker: Becker
) -> None:
    """Sync units, register devices and forward platforms."""
    _clear_setup_repairs(hass, entry)

    # Initialize all units of configured covers in the db file and send a
    # stop command for sync. Sequential on purpose: RF commands must not
    # overlap and pybecker paces them with sleeps.
    for subentry in entry.subentries.values():
        if subentry.subentry_type != SUBENTRY_TYPE_COVER:
            continue
        try:
            await becker.init_unconfigured_unit(
                subentry.data[CONF_CHANNEL], name=subentry.title
            )
        except BeckerConnectionError as err:
            raise ConfigEntryNotReady(
                f"Could not initialize Becker unit for {subentry.title}: {err}"
            ) from err

    device_registry = dr.async_get(hass)
    device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        manufacturer=MANUFACTURER,
        name="Centronic stick",
        model="Centronic USB stick",
    )
    _remove_stale_cover_devices(hass, entry)

    entry.async_on_unload(entry.add_update_listener(_update_listener))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def async_unload_entry(hass: HomeAssistant, entry: BeckerConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        # Stops the communicator thread (blocking join) and closes the db
        await hass.async_add_executor_job(entry.runtime_data.close)
    return unload_ok


async def _update_listener(hass: HomeAssistant, entry: BeckerConfigEntry) -> None:
    """Reload the entry when subentries change."""
    hass.config_entries.async_schedule_reload(entry.entry_id)

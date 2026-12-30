"""Config flow for the Becker integration."""

import logging
import os
import shutil
import tempfile
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.components.http.auth import async_sign_path
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import (
    CONF_DEVICE,
    CONF_FILENAME,
    CONF_FRIENDLY_NAME,
    CONF_HOST,
    CONF_PORT,
    CONF_VALUE_TEMPLATE,
)
from homeassistant.core import DOMAIN as HOMEASSISTANT_DOMAIN
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.issue_registry import IssueSeverity, async_create_issue
from homeassistant.helpers.selector import (
    BooleanSelector,
    FileSelector,
    FileSelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SerialPortSelector,
    TemplateSelector,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.util import dt as dt_util

from homeassistant.helpers.service_info.usb import UsbServiceInfo
from .const import (
    BACKUP_PREFIX,
    CHANNEL_PATTERN,
    CONF_CHANNEL,
    CONF_COMMAND_RETRY_DELAY,
    CONF_COMMAND_RETRY_MAX,
    CONF_CONNECTION_TYPE,
    CONF_COVERS,
    CONF_INTERMEDIATE_DISABLE,
    CONF_INTERMEDIATE_POSITION,
    CONF_INTERMEDIATE_POSITION_DOWN,
    CONF_INTERMEDIATE_POSITION_UP,
    CONF_PAIR,
    CONF_QUEUE_SIZE,
    CONF_REMOTE_ID,
    CONF_STATE_TEXT,
    CONF_TILT_BLIND,
    CONF_TILT_INTERMEDIATE,
    CONF_TILT_TIME_BLIND,
    CONF_TRAVELLING_TIME_DOWN,
    CONF_TRAVELLING_TIME_UP,
    CONF_UPLOAD,
    CONNECTION_TYPE_NETWORK,
    CONNECTION_TYPE_SERIAL,
    DEFAULT_COMMAND_RETRY_DELAY,
    DEFAULT_COMMAND_RETRY_MAX,
    DEFAULT_DB_FILENAME,
    DEFAULT_DEVICE,
    DEFAULT_QUEUE_SIZE,
    DEFAULT_TCP_PORT,
    DOMAIN,
    DOWNLOAD_LINK_TTL_MINUTES,
    DOWNLOAD_URL,
    INTERMEDIATE_POSITION,
    REMOTE_ID,
    SUBENTRY_TYPE_COVER,
    TILT_TIME,
    VENTILATION_POSITION,
)
from .pybecker.becker_helper import BeckerConnection, BeckerConnectionError

_LOGGER = logging.getLogger(__name__)

COVER_OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_FRIENDLY_NAME): TextSelector(),
        vol.Optional(CONF_VALUE_TEMPLATE): TemplateSelector(),
        vol.Optional(CONF_REMOTE_ID): TextSelector(),
        vol.Optional(CONF_TRAVELLING_TIME_DOWN): NumberSelector(
            NumberSelectorConfig(
                min=0, step=0.1, mode=NumberSelectorMode.BOX, unit_of_measurement="s"
            )
        ),
        vol.Optional(CONF_TRAVELLING_TIME_UP): NumberSelector(
            NumberSelectorConfig(
                min=0, step=0.1, mode=NumberSelectorMode.BOX, unit_of_measurement="s"
            )
        ),
        vol.Optional(CONF_INTERMEDIATE_POSITION, default=True): BooleanSelector(),
        vol.Optional(
            CONF_INTERMEDIATE_POSITION_UP, default=VENTILATION_POSITION
        ): NumberSelector(
            NumberSelectorConfig(
                min=0, max=100, mode=NumberSelectorMode.BOX, unit_of_measurement="%"
            )
        ),
        vol.Optional(
            CONF_INTERMEDIATE_POSITION_DOWN, default=INTERMEDIATE_POSITION
        ): NumberSelector(
            NumberSelectorConfig(
                min=0, max=100, mode=NumberSelectorMode.BOX, unit_of_measurement="%"
            )
        ),
        vol.Optional(CONF_TILT_INTERMEDIATE): BooleanSelector(),
        vol.Optional(CONF_TILT_BLIND, default=False): BooleanSelector(),
        vol.Optional(CONF_TILT_TIME_BLIND, default=TILT_TIME): NumberSelector(
            NumberSelectorConfig(
                min=0, step=0.1, mode=NumberSelectorMode.BOX, unit_of_measurement="s"
            )
        ),
    }
)

COVER_ADD_SCHEMA = vol.Schema(
    {vol.Required(CONF_CHANNEL): TextSelector()}
).extend(COVER_OPTIONS_SCHEMA.schema)

PAIR_SCHEMA = vol.Schema(
    {vol.Required(CONF_PAIR, default=True): BooleanSelector()}
)


def _test_connection(device: str) -> None:
    """Open and close the connection to validate the device (blocking)."""
    BeckerConnection(device, strict=True).close()


def _is_same_device(first: str, second: str) -> bool:
    """Return if two device strings name the same port (blocking).

    Local ports are resolved first, because /dev/serial/by-id/... is a
    symlink to e.g. /dev/ttyACM0.
    """
    if first == second:
        return True
    return (
        first.startswith("/dev/")
        and second.startswith("/dev/")
        and os.path.realpath(first) == os.path.realpath(second)
    )


def _title_from_device(device: str) -> str:
    """Return a short entry title without URL credentials or filters."""
    return f"Becker ({device.partition('?')[0].rstrip('/').rsplit('/', 1)[-1]})"


def _validate_cover_input(
    user_input: dict[str, Any], require_channel: bool
) -> dict[str, str]:
    """Validate cover subentry user input."""
    errors: dict[str, str] = {}
    if require_channel and not CHANNEL_PATTERN.match(user_input[CONF_CHANNEL]):
        errors[CONF_CHANNEL] = "invalid_channel"
    remote_id = user_input.get(CONF_REMOTE_ID)
    if remote_id and not REMOTE_ID.search(remote_id.upper()):
        errors[CONF_REMOTE_ID] = "invalid_remote_id"
    return errors


def _import_cover_data(slug: str, cover_config: dict[str, Any]) -> dict[str, Any]:
    """Map a validated YAML cover config onto subentry data."""
    data: dict[str, Any] = {CONF_CHANNEL: cover_config[CONF_CHANNEL]}
    for key in (
        CONF_FRIENDLY_NAME,
        CONF_REMOTE_ID,
        CONF_TRAVELLING_TIME_DOWN,
        CONF_TRAVELLING_TIME_UP,
        CONF_INTERMEDIATE_POSITION_UP,
        CONF_INTERMEDIATE_POSITION_DOWN,
        CONF_TILT_INTERMEDIATE,
        CONF_TILT_BLIND,
        CONF_TILT_TIME_BLIND,
    ):
        if key in cover_config:
            data[key] = cover_config[key]
    data.setdefault(CONF_FRIENDLY_NAME, slug)
    # Templates are not JSON serializable - store the template string
    if (template := cover_config.get(CONF_VALUE_TEMPLATE)) is not None:
        data[CONF_VALUE_TEMPLATE] = template.template
    # Collapse the deprecated intermediate_position_disable key
    intermediate_disable = cover_config.get(CONF_INTERMEDIATE_DISABLE, False)
    data[CONF_INTERMEDIATE_POSITION] = (
        cover_config.get(CONF_INTERMEDIATE_POSITION, True) and not intermediate_disable
    )
    return data


class BeckerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for a Becker Centronic stick."""

    VERSION = 1
    MINOR_VERSION = 2

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return subentries supported by this integration."""
        return {SUBENTRY_TYPE_COVER: CoverSubentryFlowHandler}

    _usb_device: str

    async def async_step_usb(self, discovery_info: UsbServiceInfo) -> ConfigFlowResult:
        """Handle a Centronic stick found on a USB port."""
        device = discovery_info.device
        await self.async_set_unique_id(device)
        self._abort_if_unique_id_configured()
        # An entry may name the same port differently, e.g. /dev/ttyACM0
        for entry in self._async_current_entries(include_ignore=False):
            if await self.hass.async_add_executor_job(
                _is_same_device, entry.data[CONF_DEVICE], device
            ):
                return self.async_abort(reason="already_configured")
        self._usb_device = device
        self.context["title_placeholders"] = {
            "name": discovery_info.description or "Centronic"
        }
        return await self.async_step_usb_confirm()

    async def async_step_usb_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm the setup of a discovered stick."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self.hass.async_add_executor_job(
                    _test_connection, self._usb_device
                )
            except BeckerConnectionError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_create_entry(
                    title=_title_from_device(self._usb_device),
                    data={
                        CONF_CONNECTION_TYPE: CONNECTION_TYPE_SERIAL,
                        CONF_DEVICE: self._usb_device,
                        CONF_FILENAME: DEFAULT_DB_FILENAME,
                    },
                )

        self._set_confirm_only()
        return self.async_show_form(
            step_id="usb_confirm",
            description_placeholders={"device": self._usb_device},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the import/export options flow."""
        return BeckerOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user pick the connection type."""
        return self.async_show_menu(
            step_id="user",
            menu_options=[CONNECTION_TYPE_SERIAL, CONNECTION_TYPE_NETWORK],
        )

    async def async_step_serial(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure a locally connected Centronic stick."""
        errors: dict[str, str] = {}

        if user_input is not None:
            device = user_input[CONF_DEVICE]
            await self.async_set_unique_id(device)
            self._abort_if_unique_id_configured()
            try:
                await self.hass.async_add_executor_job(_test_connection, device)
            except BeckerConnectionError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_create_entry(
                    title=_title_from_device(device),
                    data={
                        CONF_CONNECTION_TYPE: CONNECTION_TYPE_SERIAL,
                        CONF_DEVICE: device,
                        CONF_FILENAME: user_input.get(
                            CONF_FILENAME, DEFAULT_DB_FILENAME
                        ),
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_DEVICE, default=DEFAULT_DEVICE): SerialPortSelector(),
                vol.Optional(
                    CONF_FILENAME, default=DEFAULT_DB_FILENAME
                ): TextSelector(),
            }
        )
        return self.async_show_form(
            step_id=CONNECTION_TYPE_SERIAL, data_schema=schema, errors=errors
        )

    async def async_step_network(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure a stick reachable through a serial-to-TCP bridge."""
        errors: dict[str, str] = {}

        if user_input is not None:
            host = user_input[CONF_HOST]
            port = user_input[CONF_PORT]
            # pybecker resolves "host:port" to socket://host:port itself
            device = f"{host}:{port}"
            await self.async_set_unique_id(f"socket://{device}")
            self._abort_if_unique_id_configured()
            try:
                await self.hass.async_add_executor_job(_test_connection, device)
            except BeckerConnectionError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_create_entry(
                    title=f"Becker ({device})",
                    data={
                        CONF_CONNECTION_TYPE: CONNECTION_TYPE_NETWORK,
                        CONF_DEVICE: device,
                        CONF_HOST: host,
                        CONF_PORT: port,
                        CONF_FILENAME: user_input.get(
                            CONF_FILENAME, DEFAULT_DB_FILENAME
                        ),
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST): TextSelector(),
                vol.Required(CONF_PORT, default=DEFAULT_TCP_PORT): vol.All(
                    NumberSelector(
                        NumberSelectorConfig(
                            min=1, max=65535, mode=NumberSelectorMode.BOX
                        )
                    ),
                    vol.Coerce(int),
                ),
            }
        )
        schema = schema.extend(
            {
                vol.Optional(
                    CONF_FILENAME, default=DEFAULT_DB_FILENAME
                ): TextSelector()
            }
        )
        return self.async_show_form(
            step_id=CONNECTION_TYPE_NETWORK, data_schema=schema, errors=errors
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfigure how Home Assistant connects to the Centronic stick."""
        return self.async_show_menu(
            step_id="reconfigure",
            menu_options=["reconfigure_serial", "reconfigure_network"],
        )

    @callback
    def _async_update_entry_and_abort(
        self, entry: ConfigEntry, data_updates: dict[str, Any]
    ) -> ConfigFlowResult:
        """Save new connection data and reload the entry exactly once."""
        if entry.update_listeners:
            # A loaded entry reloads itself through its update listener
            return self.async_update_and_abort(entry, data_updates=data_updates)
        return self.async_update_reload_and_abort(entry, data_updates=data_updates)

    async def _async_test_reconfigured_device(
        self, entry: ConfigEntry, device: str
    ) -> None:
        """Validate a replacement device for an existing entry.

        Ports are opened exclusively, so the port the running entry holds
        cannot be opened a second time. Its open connection is proof enough.
        """
        if (
            entry.state is ConfigEntryState.LOADED
            and entry.runtime_data.communicator.is_available()
            and await self.hass.async_add_executor_job(
                _is_same_device, entry.data[CONF_DEVICE], device
            )
        ):
            return
        await self.hass.async_add_executor_job(_test_connection, device)

    async def async_step_reconfigure_serial(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfigure an existing entry to use a serial connection."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            device = user_input[CONF_DEVICE]
            try:
                await self._async_test_reconfigured_device(entry, device)
            except BeckerConnectionError:
                errors["base"] = "cannot_connect"
            else:
                return self._async_update_entry_and_abort(
                    entry,
                    data_updates={
                        CONF_CONNECTION_TYPE: CONNECTION_TYPE_SERIAL,
                        CONF_DEVICE: device,
                        CONF_FILENAME: user_input.get(
                            CONF_FILENAME,
                            entry.data.get(CONF_FILENAME, DEFAULT_DB_FILENAME),
                        ),
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_DEVICE,
                    default=entry.data.get(CONF_DEVICE, DEFAULT_DEVICE),
                ): SerialPortSelector(),
                vol.Optional(
                    CONF_FILENAME,
                    default=entry.data.get(CONF_FILENAME, DEFAULT_DB_FILENAME),
                ): TextSelector(),
            }
        )
        return self.async_show_form(
            step_id="reconfigure_serial",
            data_schema=self.add_suggested_values_to_schema(schema, user_input or {}),
            errors=errors,
        )

    async def async_step_reconfigure_network(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfigure an existing entry to use a network connection."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            host = user_input[CONF_HOST]
            port = user_input[CONF_PORT]
            device = f"{host}:{port}"
            try:
                await self._async_test_reconfigured_device(entry, device)
            except BeckerConnectionError:
                errors["base"] = "cannot_connect"
            else:
                return self._async_update_entry_and_abort(
                    entry,
                    data_updates={
                        CONF_CONNECTION_TYPE: CONNECTION_TYPE_NETWORK,
                        CONF_DEVICE: device,
                        CONF_HOST: host,
                        CONF_PORT: port,
                        CONF_FILENAME: user_input.get(
                            CONF_FILENAME,
                            entry.data.get(CONF_FILENAME, DEFAULT_DB_FILENAME),
                        ),
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_HOST,
                    default=entry.data.get(CONF_HOST, ""),
                ): TextSelector(),
                vol.Required(
                    CONF_PORT,
                    default=entry.data.get(CONF_PORT, DEFAULT_TCP_PORT),
                ): vol.All(
                    NumberSelector(
                        NumberSelectorConfig(
                            min=1, max=65535, mode=NumberSelectorMode.BOX
                        )
                    ),
                    vol.Coerce(int),
                ),
                vol.Optional(
                    CONF_FILENAME,
                    default=entry.data.get(CONF_FILENAME, DEFAULT_DB_FILENAME),
                ): TextSelector(),
            }
        )
        return self.async_show_form(
            step_id="reconfigure_network",
            data_schema=self.add_suggested_values_to_schema(schema, user_input or {}),
            errors=errors,
        )

    async def async_step_import(self, import_data: dict[str, Any]) -> ConfigFlowResult:
        """Import the YAML cover platform configuration."""
        async_create_issue(
            self.hass,
            HOMEASSISTANT_DOMAIN,
            f"deprecated_yaml_{DOMAIN}",
            breaks_in_ha_version="2026.12.0",
            is_fixable=False,
            issue_domain=DOMAIN,
            severity=IssueSeverity.WARNING,
            translation_key="deprecated_yaml",
            translation_placeholders={
                "domain": DOMAIN,
                "integration_title": "Becker",
            },
        )

        device = import_data.get(CONF_DEVICE) or DEFAULT_DEVICE
        # Mirror pybecker's device detection to derive the connection type
        if "/" in device or device.upper().startswith("COM"):
            connection_type = CONNECTION_TYPE_SERIAL
            unique_id = device
            data: dict[str, Any] = {
                CONF_CONNECTION_TYPE: connection_type,
                CONF_DEVICE: device,
            }
        else:
            connection_type = CONNECTION_TYPE_NETWORK
            host, _, port = device.partition(":")
            port_number = int(port) if port else DEFAULT_TCP_PORT
            device = f"{host}:{port_number}"
            unique_id = f"socket://{device}"
            data = {
                CONF_CONNECTION_TYPE: connection_type,
                CONF_DEVICE: device,
                CONF_HOST: host,
                CONF_PORT: port_number,
            }
        data[CONF_FILENAME] = import_data.get(CONF_FILENAME) or DEFAULT_DB_FILENAME

        await self.async_set_unique_id(unique_id)
        self._abort_if_unique_id_configured()

        # Connection is intentionally not tested here: if the stick is
        # offline during a restart, entry setup retries via
        # ConfigEntryNotReady instead of dropping the YAML covers.
        subentries = []
        for slug, cover_config in import_data[CONF_COVERS].items():
            cover_data = _import_cover_data(slug, cover_config)
            subentries.append(
                {
                    "subentry_type": SUBENTRY_TYPE_COVER,
                    "data": cover_data,
                    "title": cover_data[CONF_FRIENDLY_NAME],
                    "unique_id": cover_data[CONF_CHANNEL],
                }
            )

        return self.async_create_entry(
            title="Becker", data=data, subentries=subentries
        )


class CoverSubentryFlowHandler(ConfigSubentryFlow):
    """Handle adding and reconfiguring covers."""

    def __init__(self) -> None:
        """Init the cover subentry flow."""
        self._cover_input: dict[str, Any] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add a new cover."""
        errors: dict[str, str] = {}

        if user_input is not None:
            errors = _validate_cover_input(user_input, require_channel=True)
            channel = user_input[CONF_CHANNEL]
            if not errors:
                for subentry in self._get_entry().subentries.values():
                    if subentry.unique_id == channel:
                        errors[CONF_CHANNEL] = "already_configured"
                        break
            if not errors:
                self._cover_input = user_input
                return await self.async_step_pair()

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                COVER_ADD_SCHEMA, user_input
            ),
            errors=errors,
        )

    async def async_step_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Optionally pair the receiver before creating the cover."""
        channel = self._cover_input[CONF_CHANNEL]

        if user_input is not None:
            entry = self._get_entry()
            if user_input[CONF_PAIR] and entry.state is ConfigEntryState.LOADED:
                await entry.runtime_data.pair(channel)
            return self.async_create_entry(
                title=self._cover_input.get(CONF_FRIENDLY_NAME)
                or f"Channel {channel}",
                data=self._cover_input,
                unique_id=channel,
            )

        return self.async_show_form(
            step_id="pair",
            data_schema=PAIR_SCHEMA,
            description_placeholders={CONF_CHANNEL: channel},
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Reconfigure an existing cover. The channel is immutable."""
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}

        if user_input is not None:
            errors = _validate_cover_input(user_input, require_channel=False)
            if not errors:
                return self.async_update_and_abort(
                    self._get_entry(),
                    subentry,
                    title=user_input.get(CONF_FRIENDLY_NAME) or subentry.title,
                    data_updates={
                        **user_input,
                        CONF_CHANNEL: subentry.data[CONF_CHANNEL],
                    },
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                COVER_OPTIONS_SCHEMA, user_input or subentry.data
            ),
            description_placeholders={CONF_CHANNEL: subentry.data[CONF_CHANNEL]},
            errors=errors,
        )


@asynccontextmanager
async def _entry_operation_lock(entry: ConfigEntry):
    """Serialize database maintenance with live Becker commands."""
    becker = entry.runtime_data if entry.state is ConfigEntryState.LOADED else None
    if becker is None or not hasattr(becker, "operation_lock"):
        yield None
        return
    async with becker.operation_lock:
        yield becker


class BeckerOptionsFlow(OptionsFlow):
    """Import and export the shutter database from the UI."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the import/export menu."""
        return self.async_show_menu(
            step_id="init",
            menu_options=[
                "communication_settings",
                "export_json",
                "import_json",
                "export_db",
                "import_db",
            ],
        )

    async def async_step_communication_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Configure RF command queue and retry behavior."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_QUEUE_SIZE,
                    default=self.config_entry.options.get(
                        CONF_QUEUE_SIZE, DEFAULT_QUEUE_SIZE
                    ),
                ): vol.All(vol.Coerce(int), vol.Range(min=10, max=1000)),
                vol.Required(
                    CONF_COMMAND_RETRY_MAX,
                    default=self.config_entry.options.get(
                        CONF_COMMAND_RETRY_MAX, DEFAULT_COMMAND_RETRY_MAX
                    ),
                ): vol.All(vol.Coerce(int), vol.Range(min=0, max=10)),
                vol.Required(
                    CONF_COMMAND_RETRY_DELAY,
                    default=self.config_entry.options.get(
                        CONF_COMMAND_RETRY_DELAY, DEFAULT_COMMAND_RETRY_DELAY
                    ),
                ): vol.All(vol.Coerce(float), vol.Range(min=0.1, max=10.0)),
            }
        )
        return self.async_show_form(
            step_id="communication_settings", data_schema=schema
        )

    def _download_url(self, fmt: str) -> str:
        """Build a short-lived signed download URL for the given format."""
        path = DOWNLOAD_URL.format(entry_id=self.config_entry.entry_id, fmt=fmt)
        return async_sign_path(
            self.hass, path, timedelta(minutes=DOWNLOAD_LINK_TTL_MINUTES)
        )

    async def _db_path(self) -> str:
        """Resolve the database file path for this entry."""
        from . import _resolve_db_path

        return await self.hass.async_add_executor_job(
            _resolve_db_path,
            self.hass.config.config_dir,
            self.config_entry.data.get(CONF_FILENAME),
        )

    async def async_step_export_json(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Offer the JSON state as a download link and inline copy."""
        if user_input is not None:
            return self.async_abort(reason="export_done")

        from .db_transfer import dump_state_json, read_units

        db_path = await self._db_path()
        units = await self.hass.async_add_executor_job(read_units, db_path)
        inline = dump_state_json(units, dt_util.now().isoformat())
        return self.async_show_form(
            step_id="export_json",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_STATE_TEXT, default=inline): TextSelector(
                        TextSelectorConfig(
                            multiline=True, type=TextSelectorType.TEXT
                        )
                    )
                }
            ),
            description_placeholders={"download_url": self._download_url("json")},
        )

    async def async_step_export_db(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Offer the raw .db file as a download link."""
        if user_input is not None:
            return self.async_abort(reason="export_done")
        return self.async_show_form(
            step_id="export_db",
            data_schema=vol.Schema({}),
            description_placeholders={"download_url": self._download_url("db")},
        )

    def _backup_path(self, suffix: str) -> str:
        """Return a timestamped backup file path in the config directory."""
        stamp = dt_util.now().strftime("%Y%m%d_%H%M%S")
        return self.hass.config.path(f"{BACKUP_PREFIX}{stamp}{suffix}")

    async def async_step_import_json(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Upload and apply a JSON state export."""
        from .db_transfer import (
            StateFormatError,
            StateJSONError,
            StateRollbackError,
            apply_units,
            dump_state_json,
            ensure_no_rollback,
            parse_state_json,
            read_units,
        )

        errors: dict[str, str] = {}
        if user_input is not None:
            raw = await self.hass.async_add_executor_job(
                _read_upload, self.hass, user_input[CONF_UPLOAD]
            )
            try:
                rows = parse_state_json(raw)
            except StateJSONError:
                errors["base"] = "invalid_json"
            except StateFormatError:
                errors["base"] = "invalid_format"
            if not errors:
                db_path = await self._db_path()
                async with _entry_operation_lock(self.config_entry):
                    current = await self.hass.async_add_executor_job(
                        read_units, db_path
                    )
                    try:
                        ensure_no_rollback(current, rows)
                    except StateRollbackError:
                        errors["base"] = "rollback_detected"
                    if not errors:
                        backup = self._backup_path(".json")
                        await self.hass.async_add_executor_job(
                            _write_text,
                            backup,
                            dump_state_json(current, dt_util.now().isoformat()),
                        )
                        await self.hass.async_add_executor_job(
                            apply_units, db_path, rows
                        )
                if errors:
                    return self.async_show_form(
                        step_id="import_json",
                        data_schema=vol.Schema(
                            {
                                vol.Required(CONF_UPLOAD): FileSelector(
                                    FileSelectorConfig(
                                        accept=".json,application/json"
                                    )
                                )
                            }
                        ),
                        errors=errors,
                    )
                return self.async_abort(reason="import_done")

        return self.async_show_form(
            step_id="import_json",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_UPLOAD): FileSelector(
                        FileSelectorConfig(accept=".json,application/json")
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_import_db(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Upload and swap in a raw .db file."""
        from .db_transfer import (
            StateRollbackError,
            ensure_no_rollback,
            is_valid_becker_db,
            read_units,
        )

        errors: dict[str, str] = {}
        if user_input is not None:
            path = await self.hass.async_add_executor_job(
                _copy_upload, self.hass, user_input[CONF_UPLOAD]
            )
            try:
                valid = await self.hass.async_add_executor_job(
                    is_valid_becker_db, path
                )
                if not valid:
                    errors["base"] = "invalid_db"
                else:
                    db_path = Path(await self._db_path())
                    incoming = await self.hass.async_add_executor_job(
                        read_units, str(path)
                    )
                    async with _entry_operation_lock(self.config_entry) as becker:
                        current = await self.hass.async_add_executor_job(
                            read_units, str(db_path)
                        )
                        try:
                            ensure_no_rollback(current, incoming)
                        except StateRollbackError:
                            errors["base"] = "rollback_detected"
                        if not errors:
                            backup = Path(self._backup_path(".db"))
                            if becker is None:
                                await self.hass.async_add_executor_job(
                                    _swap_db, db_path, path, backup
                                )
                            else:
                                await self.hass.async_add_executor_job(
                                    _swap_live_db,
                                    becker,
                                    db_path,
                                    path,
                                    backup,
                                )
            finally:
                await self.hass.async_add_executor_job(_remove_upload_copy, path)
            if not errors:
                self.hass.config_entries.async_schedule_reload(
                    self.config_entry.entry_id
                )
                return self.async_abort(reason="import_done")

        return self.async_show_form(
            step_id="import_db",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_UPLOAD): FileSelector(
                        FileSelectorConfig(accept=".db,application/octet-stream")
                    )
                }
            ),
            errors=errors,
        )


def _read_upload(hass: HomeAssistant, file_id: str) -> bytes:
    """Return the content of an uploaded file (blocking, run in executor)."""
    with process_uploaded_file(hass, file_id) as path:
        return path.read_bytes()


def _copy_upload(hass: HomeAssistant, file_id: str) -> Path:
    """Copy an uploaded file to a private folder (blocking, run in executor).

    Leaving process_uploaded_file deletes the upload, which must not happen in
    the event loop. The caller removes the copy with _remove_upload_copy.
    """
    with process_uploaded_file(hass, file_id) as path:
        folder = Path(tempfile.mkdtemp(prefix="becker-import-"))
        try:
            return Path(shutil.copy2(path, folder / "upload.db"))
        except OSError:
            shutil.rmtree(folder, ignore_errors=True)
            raise


def _remove_upload_copy(path: Path) -> None:
    """Remove the folder created by _copy_upload (blocking, run in executor)."""
    shutil.rmtree(path.parent, ignore_errors=True)


def _write_text(path: str, text: str) -> None:
    """Write text to a file (blocking, run in executor)."""
    with open(path, "w", encoding="utf-8") as file:
        file.write(text)


def _swap_live_db(becker, db_path: Path, uploaded: Path, backup: Path) -> None:
    """Atomically replace a live database and reopen the runtime connection."""
    from .db_transfer import consistent_copy
    from .pybecker.database import Database

    consistent_copy(db_path, backup)
    tmp = db_path.with_name(db_path.name + ".new")
    shutil.copy2(uploaded, tmp)
    os.replace(tmp, db_path)

    old_db = becker.db
    old_db.close()
    try:
        becker.db = Database(str(db_path))
    except Exception:
        restore = db_path.with_name(db_path.name + ".restore")
        shutil.copy2(backup, restore)
        os.replace(restore, db_path)
        becker.db = Database(str(db_path))
        raise


def _swap_db(db_path: Path, uploaded: Path, backup: Path) -> None:
    """Back up the live db consistently, then atomically swap in the upload.

    consistent_copy uses sqlite's backup API so the backup is a clean snapshot
    even though the entry's Becker still holds an open connection; os.replace
    swaps atomically so the live connection keeps its old inode until reload.
    """
    from .db_transfer import consistent_copy

    if db_path.exists():
        consistent_copy(db_path, backup)
    tmp = db_path.with_name(db_path.name + ".new")
    shutil.copy2(uploaded, tmp)
    os.replace(tmp, db_path)

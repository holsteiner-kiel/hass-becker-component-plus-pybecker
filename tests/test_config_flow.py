"""Tests for the becker config flow."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_IMPORT, SOURCE_RECONFIGURE, SOURCE_USB, SOURCE_USER
from homeassistant.const import CONF_DEVICE, CONF_FILENAME, CONF_HOST, CONF_PORT
from homeassistant.core import DOMAIN as HOMEASSISTANT_DOMAIN, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir

from homeassistant.helpers.service_info.usb import UsbServiceInfo

from custom_components.becker.const import (
    CONF_CHANNEL,
    CONF_CONNECTION_TYPE,
    CONF_INTERMEDIATE_DISABLE,
    CONF_INTERMEDIATE_POSITION,
    CONF_PAIR,
    CONF_REMOTE_ID,
    CONF_TRAVELLING_TIME_DOWN,
    CONF_TRAVELLING_TIME_UP,
    CONNECTION_TYPE_NETWORK,
    CONNECTION_TYPE_SERIAL,
    DEFAULT_DB_FILENAME,
    DOMAIN,
    SUBENTRY_TYPE_COVER,
)
from custom_components.becker.config_flow import (
    CoverSubentryFlowHandler,
    _import_cover_data,
    _swap_db,
    _swap_live_db,
    _is_same_device,
    _test_connection,
    _title_from_device,
    _validate_cover_input,
)
from custom_components.becker.pybecker.becker_helper import BeckerConnectionError

TEST_DEVICE = "/dev/ttyUSB0"


async def setup_integration(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """Set up the becker integration."""
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.usefixtures("mock_setup_entry", "mock_test_connection")
async def test_user_serial_flow(hass: HomeAssistant) -> None:
    """Test the serial happy path."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.MENU

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": CONNECTION_TYPE_SERIAL}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == CONNECTION_TYPE_SERIAL

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE: TEST_DEVICE}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Becker (ttyUSB0)"
    assert result["data"] == {
        CONF_CONNECTION_TYPE: CONNECTION_TYPE_SERIAL,
        CONF_DEVICE: TEST_DEVICE,
        CONF_FILENAME: DEFAULT_DB_FILENAME,
    }
    assert result["result"].unique_id == TEST_DEVICE


@pytest.mark.usefixtures("mock_setup_entry", "mock_test_connection")
async def test_user_network_flow(hass: HomeAssistant) -> None:
    """Test the network happy path."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": CONNECTION_TYPE_NETWORK}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == CONNECTION_TYPE_NETWORK

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.168.1.20", CONF_PORT: 5000}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Becker (192.168.1.20:5000)"
    assert result["data"] == {
        CONF_CONNECTION_TYPE: CONNECTION_TYPE_NETWORK,
        CONF_DEVICE: "192.168.1.20:5000",
        CONF_HOST: "192.168.1.20",
        CONF_PORT: 5000,
        CONF_FILENAME: DEFAULT_DB_FILENAME,
    }
    assert result["result"].unique_id == "socket://192.168.1.20:5000"


@pytest.mark.usefixtures("mock_setup_entry")
async def test_user_serial_cannot_connect(
    hass: HomeAssistant, mock_test_connection: MagicMock
) -> None:
    """Test error handling and recovery on connection failure."""
    mock_test_connection.side_effect = BeckerConnectionError("no stick")

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": CONNECTION_TYPE_SERIAL}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE: TEST_DEVICE}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}

    mock_test_connection.side_effect = None
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE: TEST_DEVICE}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.usefixtures("mock_setup_entry", "mock_test_connection")
async def test_user_serial_already_configured(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test that the same stick cannot be added twice."""
    mock_config_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": CONNECTION_TYPE_SERIAL}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE: TEST_DEVICE}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.usefixtures("mock_setup_entry")
async def test_import_flow(
    hass: HomeAssistant, issue_registry: ir.IssueRegistry
) -> None:
    """Test importing a YAML platform configuration."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_IMPORT},
        data={
            CONF_DEVICE: TEST_DEVICE,
            "covers": {
                "kitchen": {
                    CONF_CHANNEL: "1",
                    "friendly_name": "Kitchen",
                    CONF_TRAVELLING_TIME_DOWN: 20.0,
                    CONF_TRAVELLING_TIME_UP: 22.0,
                    CONF_INTERMEDIATE_POSITION: True,
                },
                "living_room": {
                    CONF_CHANNEL: "2:1",
                    CONF_INTERMEDIATE_POSITION: True,
                    CONF_INTERMEDIATE_DISABLE: True,
                },
            },
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        CONF_CONNECTION_TYPE: CONNECTION_TYPE_SERIAL,
        CONF_DEVICE: TEST_DEVICE,
        CONF_FILENAME: DEFAULT_DB_FILENAME,
    }

    subentries = list(result["result"].subentries.values())
    assert len(subentries) == 2
    kitchen = next(s for s in subentries if s.unique_id == "1")
    assert kitchen.title == "Kitchen"
    assert kitchen.data[CONF_TRAVELLING_TIME_DOWN] == 20.0
    living = next(s for s in subentries if s.unique_id == "2:1")
    assert living.title == "living_room"
    # The deprecated intermediate_position_disable key is collapsed
    assert CONF_INTERMEDIATE_DISABLE not in living.data
    assert living.data[CONF_INTERMEDIATE_POSITION] is False

    assert issue_registry.async_get_issue(
        HOMEASSISTANT_DOMAIN, f"deprecated_yaml_{DOMAIN}"
    )


@pytest.mark.usefixtures("mock_setup_entry")
async def test_import_flow_already_configured(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test that a repeated import aborts."""
    mock_config_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_IMPORT},
        data={CONF_DEVICE: TEST_DEVICE, "covers": {}},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.usefixtures("mock_becker")
async def test_subentry_add_cover(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test adding a cover subentry, including channel validation."""
    await setup_integration(hass, mock_config_entry)

    result = await hass.config_entries.subentries.async_init(
        (mock_config_entry.entry_id, SUBENTRY_TYPE_COVER),
        context={"source": SOURCE_USER},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_CHANNEL: "9",
            CONF_INTERMEDIATE_POSITION: True,
            "intermediate_position_up": 25,
            "intermediate_position_down": 75,
            "tilt_blind": False,
            "tilt_time_blind": 0.3,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_CHANNEL: "invalid_channel"}

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_CHANNEL: "2:1",
            "friendly_name": "Living room",
            CONF_REMOTE_ID: "12345:2",
            CONF_INTERMEDIATE_POSITION: True,
            "intermediate_position_up": 25,
            "intermediate_position_down": 75,
            "tilt_blind": False,
            "tilt_time_blind": 0.3,
        },
    )
    # A pairing step follows the cover details.
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "pair"

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_PAIR: False}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    assert len(mock_config_entry.subentries) == 1
    subentry = next(iter(mock_config_entry.subentries.values()))
    assert subentry.unique_id == "2:1"
    assert subentry.title == "Living room"
    assert subentry.data[CONF_REMOTE_ID] == "12345:2"
    # The pairing toggle is not persisted as cover data.
    assert CONF_PAIR not in subentry.data


@pytest.mark.usefixtures("mock_config_entry")
async def test_subentry_add_cover_pairs_on_request(
    hass: HomeAssistant,
    mock_becker: MagicMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Enabling the pairing toggle sends a TRAIN signal on the new channel."""
    await setup_integration(hass, mock_config_entry)

    result = await hass.config_entries.subentries.async_init(
        (mock_config_entry.entry_id, SUBENTRY_TYPE_COVER),
        context={"source": SOURCE_USER},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_CHANNEL: "3"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "pair"

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_PAIR: True}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    mock_becker.pair.assert_awaited_once_with("3")


@pytest.mark.usefixtures("mock_config_entry")
async def test_subentry_add_cover_skips_pairing(
    hass: HomeAssistant,
    mock_becker: MagicMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Leaving the pairing toggle off creates the cover without pairing."""
    await setup_integration(hass, mock_config_entry)

    result = await hass.config_entries.subentries.async_init(
        (mock_config_entry.entry_id, SUBENTRY_TYPE_COVER),
        context={"source": SOURCE_USER},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_CHANNEL: "3"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_PAIR: False}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    mock_becker.pair.assert_not_awaited()


@pytest.mark.usefixtures("mock_becker")
async def test_subentry_add_duplicate_channel(
    hass: HomeAssistant, mock_config_entry_with_cover: MockConfigEntry
) -> None:
    """Test that two covers cannot share a channel."""
    await setup_integration(hass, mock_config_entry_with_cover)

    result = await hass.config_entries.subentries.async_init(
        (mock_config_entry_with_cover.entry_id, SUBENTRY_TYPE_COVER),
        context={"source": SOURCE_USER},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_CHANNEL: "1",
            CONF_INTERMEDIATE_POSITION: True,
            "intermediate_position_up": 25,
            "intermediate_position_down": 75,
            "tilt_blind": False,
            "tilt_time_blind": 0.3,
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_CHANNEL: "already_configured"}


@pytest.mark.usefixtures("mock_becker")
async def test_subentry_reconfigure(
    hass: HomeAssistant, mock_config_entry_with_cover: MockConfigEntry
) -> None:
    """Test reconfiguring a cover keeps the channel."""
    await setup_integration(hass, mock_config_entry_with_cover)
    subentry = next(iter(mock_config_entry_with_cover.subentries.values()))

    result = await hass.config_entries.subentries.async_init(
        (mock_config_entry_with_cover.entry_id, SUBENTRY_TYPE_COVER),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": subentry.subentry_id},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            "friendly_name": "Kitchen window",
            CONF_TRAVELLING_TIME_DOWN: 18.5,
            CONF_TRAVELLING_TIME_UP: 19.5,
            CONF_INTERMEDIATE_POSITION: True,
            "intermediate_position_up": 25,
            "intermediate_position_down": 75,
            "tilt_blind": False,
            "tilt_time_blind": 0.3,
        },
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()

    subentry = mock_config_entry_with_cover.subentries[subentry.subentry_id]
    assert subentry.data[CONF_CHANNEL] == "1"
    assert subentry.data[CONF_TRAVELLING_TIME_DOWN] == 18.5
    assert subentry.title == "Kitchen window"


async def test_setup_and_unload(
    hass: HomeAssistant,
    mock_becker: MagicMock,
    mock_config_entry_with_cover: MockConfigEntry,
) -> None:
    """Test the entry sets up the cover and unload closes the connection."""
    await setup_integration(hass, mock_config_entry_with_cover)

    mock_becker.init_unconfigured_unit.assert_awaited_once_with("1", name="Kitchen")
    state = hass.states.get("cover.kitchen")
    assert state is not None

    assert await hass.config_entries.async_unload(
        mock_config_entry_with_cover.entry_id
    )
    await hass.async_block_till_done()
    mock_becker.close.assert_called_once()



@pytest.mark.usefixtures("mock_setup_entry")
async def test_reconfigure_serial_entry_to_network(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_test_connection: MagicMock,
) -> None:
    """Reconfigure an existing serial entry to a network bridge."""
    mock_config_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": SOURCE_RECONFIGURE,
            "entry_id": mock_config_entry.entry_id,
        },
    )
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "reconfigure"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "reconfigure_network"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure_network"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_HOST: "becker-bridge.local",
            CONF_PORT: 5001,
            CONF_FILENAME: DEFAULT_DB_FILENAME,
        },
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.data[CONF_CONNECTION_TYPE] == CONNECTION_TYPE_NETWORK
    assert mock_config_entry.data[CONF_DEVICE] == "becker-bridge.local:5001"
    assert mock_config_entry.data[CONF_HOST] == "becker-bridge.local"
    assert mock_config_entry.data[CONF_PORT] == 5001
    assert mock_config_entry.unique_id == TEST_DEVICE
    mock_test_connection.assert_called_once_with("becker-bridge.local:5001")


@pytest.mark.usefixtures("mock_setup_entry")
async def test_reconfigure_rejects_unreachable_network_target(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_test_connection: MagicMock,
) -> None:
    """Do not change entry data when the replacement connection fails."""
    original_data = dict(mock_config_entry.data)
    mock_config_entry.add_to_hass(hass)
    mock_test_connection.side_effect = BeckerConnectionError("offline")

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": SOURCE_RECONFIGURE,
            "entry_id": mock_config_entry.entry_id,
        },
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "reconfigure_network"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_HOST: "offline.local",
            CONF_PORT: 5000,
            CONF_FILENAME: DEFAULT_DB_FILENAME,
        },
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    assert mock_config_entry.data == original_data



def test_validate_cover_input_rejects_bad_remote_id() -> None:
    errors = _validate_cover_input(
        {CONF_CHANNEL: "1", CONF_REMOTE_ID: "not-a-remote"},
        require_channel=True,
    )
    assert errors == {CONF_REMOTE_ID: "invalid_remote_id"}


def test_import_cover_data_serializes_template() -> None:
    template = MagicMock()
    template.template = "{{ 42 }}"
    data = _import_cover_data(
        "roof",
        {
            CONF_CHANNEL: "3",
            "value_template": template,
            CONF_INTERMEDIATE_DISABLE: False,
        },
    )
    assert data[CONF_CHANNEL] == "3"
    assert data["friendly_name"] == "roof"
    assert data["value_template"] == "{{ 42 }}"
    assert data[CONF_INTERMEDIATE_POSITION] is True


def test_test_connection_closes_transport() -> None:
    connection = MagicMock()
    with patch(
        "custom_components.becker.config_flow.BeckerConnection",
        return_value=connection,
    ) as cls:
        _test_connection("127.0.0.1:5000")

    cls.assert_called_once_with("127.0.0.1:5000", strict=True)
    connection.close.assert_called_once()


@pytest.mark.usefixtures("mock_setup_entry")
async def test_user_network_cannot_connect(
    hass: HomeAssistant, mock_test_connection: MagicMock
) -> None:
    mock_test_connection.side_effect = BeckerConnectionError("offline")

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": CONNECTION_TYPE_NETWORK}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "offline.local", CONF_PORT: 5000}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


@pytest.mark.usefixtures("mock_setup_entry")
async def test_import_network_flow_defaults_port(
    hass: HomeAssistant,
) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_IMPORT},
        data={
            CONF_DEVICE: "becker-bridge.local",
            "covers": {},
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_CONNECTION_TYPE] == CONNECTION_TYPE_NETWORK
    assert result["data"][CONF_DEVICE] == "becker-bridge.local:5000"
    assert result["data"][CONF_HOST] == "becker-bridge.local"
    assert result["data"][CONF_PORT] == 5000


@pytest.mark.usefixtures("mock_setup_entry")
async def test_reconfigure_serial_success(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_test_connection: MagicMock,
) -> None:
    mock_config_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": SOURCE_RECONFIGURE,
            "entry_id": mock_config_entry.entry_id,
        },
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "reconfigure_serial"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_DEVICE: "/dev/ttyUSB9",
            CONF_FILENAME: "new.db",
        },
    )

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.data[CONF_DEVICE] == "/dev/ttyUSB9"
    assert mock_config_entry.data[CONF_FILENAME] == "new.db"
    mock_test_connection.assert_called_once_with("/dev/ttyUSB9")


@pytest.mark.usefixtures("mock_setup_entry")
async def test_reconfigure_serial_connection_failure(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_test_connection: MagicMock,
) -> None:
    original = dict(mock_config_entry.data)
    mock_config_entry.add_to_hass(hass)
    mock_test_connection.side_effect = BeckerConnectionError("offline")

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": SOURCE_RECONFIGURE,
            "entry_id": mock_config_entry.entry_id,
        },
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "reconfigure_serial"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_DEVICE: "/dev/ttyUSB9"},
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    assert mock_config_entry.data == original

@pytest.mark.asyncio
async def test_pair_step_does_not_transmit_when_entry_is_not_loaded() -> None:
    """Creating a subentry must not try to pair through an unloaded entry."""
    handler = CoverSubentryFlowHandler()
    handler._cover_input = {CONF_CHANNEL: "4"}
    runtime = SimpleNamespace(pair=MagicMock())
    entry = SimpleNamespace(state=None, runtime_data=runtime)
    handler._get_entry = MagicMock(return_value=entry)
    handler.async_create_entry = MagicMock(return_value={"type": "create_entry"})

    result = await handler.async_step_pair({CONF_PAIR: True})

    assert result == {"type": "create_entry"}
    runtime.pair.assert_not_called()


def test_swap_db_without_existing_database(tmp_path: Path) -> None:
    """A first database import does not require an existing backup source."""
    db_path = tmp_path / "live.db"
    uploaded = tmp_path / "uploaded.db"
    backup = tmp_path / "backup.db"
    uploaded.write_bytes(b"new-db")

    with patch("custom_components.becker.db_transfer.consistent_copy") as copy:
        _swap_db(db_path, uploaded, backup)

    assert db_path.read_bytes() == b"new-db"
    copy.assert_not_called()


def test_swap_live_db_restores_backup_when_reopen_fails(tmp_path: Path) -> None:
    """A failed live database reopen restores the previous database."""
    db_path = tmp_path / "live.db"
    uploaded = tmp_path / "uploaded.db"
    backup = tmp_path / "backup.db"
    db_path.write_bytes(b"old-db")
    uploaded.write_bytes(b"new-db")

    old_db = MagicMock()
    becker = SimpleNamespace(db=old_db)
    restored_db = MagicMock()

    def consistent_copy(source: Path, target: Path) -> None:
        target.write_bytes(Path(source).read_bytes())

    calls = 0

    def database(path: str):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("cannot reopen")
        return restored_db

    with (
        patch(
            "custom_components.becker.db_transfer.consistent_copy",
            side_effect=consistent_copy,
        ),
        patch("custom_components.becker.pybecker.database.Database", side_effect=database),
        pytest.raises(RuntimeError, match="cannot reopen"),
    ):
        _swap_live_db(becker, db_path, uploaded, backup)

    old_db.close.assert_called_once()
    assert db_path.read_bytes() == b"old-db"
    assert becker.db is restored_db



@pytest.mark.usefixtures("mock_becker")
@pytest.mark.parametrize(
    ("available", "device", "tested"),
    [
        (True, TEST_DEVICE, False),
        (False, TEST_DEVICE, True),
        (True, "/dev/ttyUSB9", True),
    ],
)
async def test_reconfigure_loaded_entry_only_tests_other_ports(
    hass: HomeAssistant,
    mock_becker: MagicMock,
    mock_config_entry: MockConfigEntry,
    mock_test_connection: MagicMock,
    available: bool,
    device: str,
    tested: bool,
) -> None:
    """The port held by the running entry must not be opened a second time."""
    await setup_integration(hass, mock_config_entry)
    mock_becker.communicator.is_available.return_value = available

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": SOURCE_RECONFIGURE,
            "entry_id": mock_config_entry.entry_id,
        },
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "reconfigure_serial"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_DEVICE: device, CONF_FILENAME: "new.db"}
    )
    await hass.async_block_till_done()

    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.data[CONF_FILENAME] == "new.db"
    # Exactly one reload
    mock_becker.close.assert_called_once()
    assert mock_test_connection.called is tested


def test_is_same_device_resolves_symlinks() -> None:
    """A by-id link and its target are the same port."""
    links = {"/dev/serial/by-id/usb-Becker": "/dev/ttyACM0"}
    with patch(
        "custom_components.becker.config_flow.os.path.realpath",
        side_effect=lambda path: links.get(path, path),
    ):
        assert _is_same_device("/dev/serial/by-id/usb-Becker", "/dev/ttyACM0")
        assert not _is_same_device("/dev/serial/by-id/usb-Becker", "/dev/ttyACM1")
    assert _is_same_device("bridge:5000", "bridge:5000")
    assert not _is_same_device("bridge:5000", "bridge:5001")


def test_title_from_device_drops_url_query() -> None:
    """Keys in ESPHome URLs must not end up in the entry title."""
    assert _title_from_device("/dev/ttyUSB0") == "Becker (ttyUSB0)"
    assert (
        _title_from_device("esphome://192.0.2.1:6053/?port_name=x&key=secret")
        == "Becker (192.0.2.1:6053)"
    )


USB_INFO = UsbServiceInfo(
    device="/dev/serial/by-id/usb-Becker-Antriebe_GmbH_CDC_RS232_v125_Centronic-if00",
    vid="2638",
    pid="0013",
    serial_number=None,
    manufacturer="Becker-Antriebe GmbH",
    description="CDC RS232 v125 Centronic",
)


@pytest.mark.usefixtures("mock_setup_entry")
async def test_usb_discovery(
    hass: HomeAssistant, mock_test_connection: MagicMock
) -> None:
    """A discovered stick is set up after confirmation, also after an error."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USB}, data=USB_INFO
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "usb_confirm"

    mock_test_connection.side_effect = BeckerConnectionError("busy")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["errors"] == {"base": "cannot_connect"}

    mock_test_connection.side_effect = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        CONF_CONNECTION_TYPE: CONNECTION_TYPE_SERIAL,
        CONF_DEVICE: USB_INFO.device,
        CONF_FILENAME: DEFAULT_DB_FILENAME,
    }
    assert result["result"].unique_id == USB_INFO.device


@pytest.mark.parametrize("same_path", [True, False])
async def test_usb_discovery_ignores_configured_stick(
    hass: HomeAssistant, same_path: bool
) -> None:
    """A configured stick is not offered again, whatever its entry calls it."""
    device = USB_INFO.device if same_path else "/dev/ttyACM0"
    MockConfigEntry(
        domain=DOMAIN, data={CONF_DEVICE: device}, unique_id=device
    ).add_to_hass(hass)
    with patch(
        "custom_components.becker.config_flow.os.path.realpath",
        return_value="/dev/ttyACM0",
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USB}, data=USB_INFO
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"

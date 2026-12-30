"""Fixtures for the becker integration tests."""

from collections.abc import Generator
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.becker.const import (
    CONF_CHANNEL,
    CONF_CONNECTION_TYPE,
    CONNECTION_TYPE_SERIAL,
    DEFAULT_DB_FILENAME,
    DOMAIN,
    SUBENTRY_TYPE_COVER,
)
from homeassistant.const import CONF_DEVICE, CONF_FILENAME
from homeassistant.core import HomeAssistant

TEST_DEVICE = "/dev/ttyUSB0"


@pytest.fixture
def hass_config_dir(hass_tmp_config_dir: str) -> str:
    """Use a per-test config dir instead of the shared package one.

    Without this, files written under hass.config.config_dir (e.g. the
    import-flow backup files) land in pytest_homeassistant's
    static testing_config directory and leak across test runs.
    """
    return hass_tmp_config_dir


@pytest.fixture
def mock_setup_entry() -> Generator[AsyncMock]:
    """Prevent actual entry setup in config flow tests."""
    with patch(
        "custom_components.becker.async_setup_entry", return_value=True
    ) as setup_entry:
        yield setup_entry


@pytest.fixture
def mock_test_connection() -> Generator[MagicMock]:
    """Mock the blocking connection test in the config flow."""
    with patch(
        "custom_components.becker.config_flow._test_connection"
    ) as test_connection:
        yield test_connection


@pytest.fixture
def mock_becker() -> Generator[MagicMock]:
    """Mock the pybecker Becker controller."""
    with patch("custom_components.becker.Becker", autospec=True) as becker_class:
        becker = becker_class.return_value
        becker.init_unconfigured_unit = AsyncMock()
        becker.pair = AsyncMock()
        becker.communicator = MagicMock()
        becker.communicator.is_available.return_value = True
        yield becker


@pytest.fixture
def uploaded_file(tmp_path: Path) -> Path:
    """Path the mocked upload resolves to; tests write content into it."""
    return tmp_path / "upload.bin"


@pytest.fixture
def mock_process_uploaded_file(uploaded_file: Path) -> Generator[MagicMock]:
    """Mock process_uploaded_file to yield the uploaded_file path."""
    ctx = MagicMock()
    ctx.__enter__.return_value = uploaded_file
    with patch(
        "custom_components.becker.config_flow.process_uploaded_file", return_value=ctx
    ) as mock_upload:
        yield mock_upload


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Return a config entry for a serial stick without covers."""
    return MockConfigEntry(
        title="Becker (ttyUSB0)",
        domain=DOMAIN,
        data={
            CONF_CONNECTION_TYPE: CONNECTION_TYPE_SERIAL,
            CONF_DEVICE: TEST_DEVICE,
            CONF_FILENAME: DEFAULT_DB_FILENAME,
        },
        unique_id=TEST_DEVICE,
    )


@pytest.fixture
def mock_config_entry_with_cover() -> MockConfigEntry:
    """Return a config entry with one cover subentry."""
    return MockConfigEntry(
        title="Becker (ttyUSB0)",
        domain=DOMAIN,
        data={
            CONF_CONNECTION_TYPE: CONNECTION_TYPE_SERIAL,
            CONF_DEVICE: TEST_DEVICE,
            CONF_FILENAME: DEFAULT_DB_FILENAME,
        },
        unique_id=TEST_DEVICE,
        subentries_data=[
            {
                "subentry_type": SUBENTRY_TYPE_COVER,
                "title": "Kitchen",
                "unique_id": "1",
                "data": {
                    CONF_CHANNEL: "1",
                    "friendly_name": "Kitchen",
                },
            }
        ],
    )


@pytest.fixture
def mock_config_entry_with_template_cover() -> MockConfigEntry:
    """Return a config entry with one cover whose position comes from a template."""
    return MockConfigEntry(
        title="Becker (ttyUSB0)",
        domain=DOMAIN,
        data={
            CONF_CONNECTION_TYPE: CONNECTION_TYPE_SERIAL,
            CONF_DEVICE: TEST_DEVICE,
            CONF_FILENAME: DEFAULT_DB_FILENAME,
        },
        unique_id=TEST_DEVICE,
        subentries_data=[
            {
                "subentry_type": SUBENTRY_TYPE_COVER,
                "title": "Kitchen",
                "unique_id": "1",
                "data": {
                    CONF_CHANNEL: "1",
                    "friendly_name": "Kitchen",
                    "value_template": "{{ states('sensor.becker_pos') | int(0) }}",
                },
            }
        ],
    )


@pytest.fixture
def mock_config_entry_with_timed_cover() -> MockConfigEntry:
    """Return a config entry with one cover that has travel times.

    Travel times enable position control (the SET_POSITION feature), which
    is what drives the live position updates during travel.
    """
    return MockConfigEntry(
        title="Becker (ttyUSB0)",
        domain=DOMAIN,
        data={
            CONF_CONNECTION_TYPE: CONNECTION_TYPE_SERIAL,
            CONF_DEVICE: TEST_DEVICE,
            CONF_FILENAME: DEFAULT_DB_FILENAME,
        },
        unique_id=TEST_DEVICE,
        subentries_data=[
            {
                "subentry_type": SUBENTRY_TYPE_COVER,
                "title": "Kitchen",
                "unique_id": "1",
                "data": {
                    CONF_CHANNEL: "1",
                    "friendly_name": "Kitchen",
                    "travelling_time_down": 10.0,
                    "travelling_time_up": 10.0,
                },
            }
        ],
    )

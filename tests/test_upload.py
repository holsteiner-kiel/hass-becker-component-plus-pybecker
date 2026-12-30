"""Uploaded files must be handled completely outside the event loop."""

import threading
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest

from custom_components.becker.config_flow import (
    _copy_upload,
    _read_upload,
    _remove_upload_copy,
)
from custom_components.becker.db_transfer import apply_units, read_units
from custom_components.becker.pybecker.database import Database
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

PROCESS = "custom_components.becker.config_flow.process_uploaded_file"


async def test_upload_helpers_run_in_the_executor(
    hass: HomeAssistant, tmp_path: Path
) -> None:
    upload = tmp_path / "upload.db"
    upload.write_bytes(b"content")
    threads: list[int] = []

    @contextmanager
    def _process(_hass, _file_id):
        threads.append(threading.get_ident())
        yield upload
        threads.append(threading.get_ident())

    with patch(PROCESS, _process):
        assert await hass.async_add_executor_job(_read_upload, hass, "id") == b"content"
        copy = await hass.async_add_executor_job(_copy_upload, hass, "id")

    assert len(threads) == 4
    assert threading.get_ident() not in threads
    assert copy.read_bytes() == b"content"
    assert copy != upload

    await hass.async_add_executor_job(_remove_upload_copy, copy)
    assert not copy.parent.exists()


def test_failed_copy_leaves_no_folder_behind(tmp_path: Path) -> None:
    folder = tmp_path / "copy"
    folder.mkdir()

    @contextmanager
    def _process(_hass, _file_id):
        yield tmp_path / "missing.db"

    with (
        patch(PROCESS, _process),
        patch(
            "custom_components.becker.config_flow.tempfile.mkdtemp",
            return_value=str(folder),
        ),
        pytest.raises(OSError),
    ):
        _copy_upload(None, "id")

    assert not folder.exists()


async def test_import_with_the_real_upload_component(
    hass: HomeAssistant, hass_storage, hass_client, mock_becker, mock_config_entry, tmp_path: Path
) -> None:
    """Upload over HTTP, import, and leave neither upload nor copy behind."""
    live = tmp_path / "live.db"
    Database(str(live)).close()
    replacement = tmp_path / "replacement.db"
    Database(str(replacement)).close()
    apply_units(
        str(replacement), [{"code": "1737b", "increment": 42, "configured": 1}]
    )
    assert await async_setup_component(hass, "file_upload", {})
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry,
        data={**mock_config_entry.data, "filename": str(live)},
    )
    client = await hass_client()
    with replacement.open("rb") as file:
        response = await client.post("/api/file_upload", data={"file": file})
    file_id = (await response.json())["file_id"]
    uploads = hass.data["file_upload"]
    folder = uploads.file_dir(file_id)
    assert folder.exists()

    options = hass.config_entries.options
    flow = await options.async_init(mock_config_entry.entry_id)
    flow = await options.async_configure(
        flow["flow_id"], {"next_step_id": "import_db"}
    )
    copies = tmp_path / "copies"
    copies.mkdir()
    with patch(
        "custom_components.becker.config_flow.tempfile.mkdtemp",
        return_value=str(copies),
    ):
        result = await options.async_configure(flow["flow_id"], {"upload": file_id})
    await hass.async_block_till_done()

    assert result["reason"] == "import_done"
    assert read_units(str(live))[0] == {
        "code": "1737b",
        "increment": 42,
        "configured": 1,
    }
    assert not folder.exists()
    assert not copies.exists()

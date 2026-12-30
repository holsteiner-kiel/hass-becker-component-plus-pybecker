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
from homeassistant.core import HomeAssistant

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

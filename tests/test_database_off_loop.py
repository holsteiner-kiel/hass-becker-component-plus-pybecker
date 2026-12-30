"""Database access must not block the event loop or reuse rolling codes."""

import asyncio
import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from custom_components.becker.pybecker import becker as becker_module
from custom_components.becker.pybecker.becker import Becker
from custom_components.becker.pybecker.database import Database


def _becker(db_path: Path) -> Becker:
    with patch.object(becker_module, "BeckerCommunicator"):
        return Becker("/dev/null", db_filename=str(db_path))


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "centronic-stick.db"
    db = Database(str(path))
    db.import_units([{"code": "1737b", "increment": 10, "configured": 1}])
    db.close()
    return path


def _increment(path: Path) -> int:
    db = Database(str(path))
    try:
        return db.get_unit(1)[1]
    finally:
        db.close()


async def test_database_calls_leave_the_event_loop(db_path: Path) -> None:
    becker = _becker(db_path)
    loop_thread = threading.get_ident()
    calls: list[tuple[str, bool]] = []
    real_db = becker.db

    def _record(name):
        def _call(*args):
            calls.append((name, threading.get_ident() == loop_thread))
            return getattr(real_db, name)(*args)

        return _call

    becker.db = MagicMock(filename=real_db.filename)
    for name in ("get_unit", "get_all_units", "set_unit"):
        getattr(becker.db, name).side_effect = _record(name)

    await becker.move_up("1")
    await becker.send("0:15", "HALT")
    await becker.send("1", "UP:0")
    await becker.list_units()
    with patch.object(becker_module.asyncio, "sleep"):
        await becker.init_unconfigured_unit("2:1")

    assert {name for name, _ in calls} == {"get_unit", "get_all_units", "set_unit"}
    assert not [name for name, on_loop in calls if on_loop]
    real_db.close()


async def test_counter_is_persisted_before_queueing(db_path: Path) -> None:
    becker = _becker(db_path)
    seen: list[int] = []
    becker.communicator.send.side_effect = lambda _: seen.append(_increment(db_path))

    await becker.pair("1")

    # TRAIN uses six codes; all of them are reserved before the first is sent
    assert seen == [16] * 6
    becker.db.close()


async def test_cancelled_command_finishes_its_write_before_the_next(
    db_path: Path,
) -> None:
    becker = _becker(db_path)
    real_set_unit = becker.db.set_unit
    started = threading.Event()
    release = threading.Event()

    def _slow_set_unit(*args):
        started.set()
        release.wait(5)
        return real_set_unit(*args)

    with patch.object(becker.db, "set_unit", side_effect=_slow_set_unit):
        cancelled = asyncio.create_task(becker.move_up("1"))
        await asyncio.to_thread(started.wait, 5)
        cancelled.cancel()
        following = asyncio.create_task(becker.pair("1"))
        await asyncio.sleep(0.05)
        cancelled.cancel()
        await asyncio.sleep(0.05)
        assert not cancelled.done()
        assert becker.operation_lock.locked()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await cancelled
        await following

    # 1 code of the cancelled command plus 6 of the pairing
    assert _increment(db_path) == 17
    assert becker.communicator.send.call_count == 6
    becker.db.close()


async def test_sticks_sharing_a_database_never_reuse_a_code(db_path: Path) -> None:
    first = _becker(db_path)
    second = _becker(db_path)
    assert first.operation_lock is second.operation_lock

    await asyncio.gather(
        *(becker.move_up("1") for _ in range(10) for becker in (first, second))
    )

    packets = [
        call.args[0]
        for becker in (first, second)
        for call in becker.communicator.send.call_args_list
    ]
    assert len(packets) == len(set(packets)) == 20
    assert _increment(db_path) == 30
    first.db.close()
    second.db.close()


def test_sticks_with_separate_databases_do_not_wait(tmp_path: Path) -> None:
    first = _becker(tmp_path / "first.db")
    second = _becker(tmp_path / "second.db")
    assert first.operation_lock is not second.operation_lock
    first.db.close()
    second.db.close()

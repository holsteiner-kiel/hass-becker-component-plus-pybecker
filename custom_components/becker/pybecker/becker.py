# pylint: disable=missing-function-docstring
# pylint: disable=missing-class-docstring
import logging
import os
import re
import asyncio
import threading
from random import randrange
from weakref import WeakValueDictionary

from .becker_helper import finalize_code
from .becker_helper import generate_code
from .becker_helper import BeckerCommunicator
from .database import Database

COMMAND_RELEASE = 0x00  # button release
COMMAND_UP = 0x20
COMMAND_UP2 = 0x21  # move up
COMMAND_UP3 = 0x22  # move up
COMMAND_UP4 = 0x23  # move up
COMMAND_UP5 = 0x24  # intermediate position "up"
COMMAND_DOWN = 0x40
COMMAND_DOWN2 = 0x41  # move down
COMMAND_DOWN3 = 0x42  # move down
COMMAND_DOWN4 = 0x43  # move down
COMMAND_DOWN5 = 0x44  # intermediate position "down" (sun protection)
COMMAND_HALT = 0x10
COMMAND_PAIR = 0x80  # pair button press
COMMAND_PAIR2 = 0x81  # pair button pressed for 3 seconds (without releasing)
COMMAND_PAIR3 = 0x82  # pair button pressed for 6 seconds (without releasing)
COMMAND_PAIR4 = 0x83  # pair button pressed for 10 seconds (without releasing)

COMMAND_CLEARPOS = 0x90
COMMAND_CLEARPOS2 = 0x91
COMMAND_CLEARPOS3 = 0x92
COMMAND_CLEARPOS4 = 0x93

# DEFAULT_DEVICE_NAME moved to becker_helper

_LOGGER = logging.getLogger(__name__)

_DB_LOCKS = WeakValueDictionary()
_DB_LOCKS_GUARD = threading.Lock()


def _operation_lock_for(filename):
    """Return the operation lock of a database file.

    Several sticks can share one database file. A command reads the
    rolling-code counter, increments it and writes it back, so commands of
    all sticks using the same file must not overlap.
    """
    path = os.path.realpath(filename)
    with _DB_LOCKS_GUARD:
        lock = _DB_LOCKS.get(path)
        if lock is None:
            lock = _DB_LOCKS[path] = asyncio.Lock()
        return lock


async def _run_db(func, *args):
    """Run a blocking database call in the executor.

    A started call is always awaited, even if the caller is cancelled:
    otherwise a late write could overwrite the rolling-code counter of a
    command that acquired the operation lock in the meantime.
    """
    future = asyncio.get_running_loop().run_in_executor(None, func, *args)
    try:
        return await asyncio.shield(future)
    except asyncio.CancelledError:
        while not future.done():
            try:
                await asyncio.wait([future])
            except asyncio.CancelledError:
                continue
        if not future.cancelled() and (err := future.exception()) is not None:
            _LOGGER.error("Database call failed after cancellation: %s", err)
        raise


class Becker:
    """
        Becker Shutter Controller
        =========================

        Use this class to perform operations on your Becker Shutter using a centronic USB Stick
        This class will as well maintain a call increment in an internal database
    """
    def __init__(
        self,
        device_name=None,
        init_dummy=False,
        db_filename=None,
        callback=None,
        availability_callback=None,
        queue_size=100,
        retry_max=3,
        retry_delay=1.0,
    ):
        """
            Create a new instance of the Becker controller

            :param  device_name: The path for the centronic stick (default /dev/serial/by-id/usb-BECKER-ANTRIEBE_GmbH_CDC_RS232_v125_Centronic-if00).
            :param  init_dummy: Boolean that indicate if the database should be initialized with a dummy unit (default False).
            :type device_name: str
            :type init_dummy: bool
        """
        self.communicator = BeckerCommunicator(
            device_name,
            callback,
            availability_callback=availability_callback,
            queue_size=queue_size,
            retry_max=retry_max,
            retry_delay=retry_delay,
        )
        self.db = Database(db_filename)
        self.operation_lock = _operation_lock_for(self.db.filename)

        # If no unit is defined create a dummy one
        units = self.db.get_all_units()
        if not units and init_dummy:
            self.db.init_dummy()

        # Start communicator thread
        self.communicator.start()

    def close(self):
        """Stop communicator thread, close device and database"""
        self.communicator.close()
        self.db.close()

    async def write(self, codes):
        """Queue RF packets without blocking Home Assistant's event loop."""
        for code in codes:
            await asyncio.to_thread(self.communicator.send, finalize_code(code))
            # Protocol pacing and queue retry sleeps live in BeckerCommunicator.

    async def run_codes(self, channel, unit, cmd, test):
        if unit[2] == 0 and cmd != "TRAIN":
            _LOGGER.error("The unit %s is not configured", (unit[0]))
            return

        # move up/down dependent on given time
        mt = re.match(r"(DOWN|UP):(\d+)", cmd)

        codes = []
        if cmd == "UP":
            codes.append(generate_code(channel, unit, COMMAND_UP))
        elif cmd == "UP2":
            codes.append(generate_code(channel, unit, COMMAND_UP5))
        elif cmd == "HALT":
            codes.append(generate_code(channel, unit, COMMAND_HALT))
        elif cmd == "RELEASE":
            codes.append(generate_code(channel, unit, COMMAND_RELEASE))
        elif cmd == "DOWN":
            codes.append(generate_code(channel, unit, COMMAND_DOWN))
        elif cmd == "DOWN2":
            codes.append(generate_code(channel, unit, COMMAND_DOWN5))
        elif cmd == "TRAIN":
            codes.append(generate_code(channel, unit, COMMAND_PAIR))
            unit[1] += 1
            codes.append(generate_code(channel, unit, COMMAND_PAIR2))
            unit[1] += 1
            codes.append(generate_code(channel, unit, 0x00))
            unit[1] += 1
            codes.append(generate_code(channel, unit, COMMAND_PAIR))
            unit[1] += 1
            codes.append(generate_code(channel, unit, COMMAND_PAIR2))
            unit[1] += 1
            codes.append(generate_code(channel, unit, 0x00))
            # set unit as configured
            unit[2] = 1
        elif cmd == "CLEARPOS":
            codes.append(generate_code(channel, unit, COMMAND_PAIR))
            unit[1] += 1
            codes.append(generate_code(channel, unit, COMMAND_CLEARPOS))
            unit[1] += 1
            codes.append(generate_code(channel, unit, COMMAND_CLEARPOS2))
            unit[1] += 1
            codes.append(generate_code(channel, unit, COMMAND_CLEARPOS3))
            unit[1] += 1
            codes.append(generate_code(channel, unit, COMMAND_CLEARPOS4))
        elif cmd == "REMOVE":
            codes.append(generate_code(channel, unit, COMMAND_PAIR2))
            unit[1] += 1
            codes.append(generate_code(channel, unit, 0x00))
            unit[1] += 1
            codes.append(generate_code(channel, unit, COMMAND_PAIR2))
            unit[1] += 1
            codes.append(generate_code(channel, unit, COMMAND_PAIR3))
            unit[1] += 1
            codes.append(generate_code(channel, unit, COMMAND_PAIR4))
        elif cmd == "TRAINMASTER":
            codes.append(generate_code(channel, unit, COMMAND_PAIR))
            unit[1] += 1
            codes.append(generate_code(channel, unit, COMMAND_PAIR2))
            unit[1] += 1
            codes.append(generate_code(channel, unit, COMMAND_PAIR3))
            unit[1] += 1
            codes.append(generate_code(channel, unit, COMMAND_PAIR4))
            # set unit as configured
            unit[2] = 1

        if mt:
            _LOGGER.info("Moving %s for %s seconds..." % (mt.group(1), mt.group(2)))
            # move down/up for a specific time
            if mt.group(1) == "UP":
                code = generate_code(channel, unit, COMMAND_UP)
            elif mt.group(1) == "DOWN":
                code = generate_code(channel, unit, COMMAND_DOWN)

            unit[1] += 1
            await _run_db(self.db.set_unit, unit, test)
            await self.write([code])

            await asyncio.sleep(int(mt.group(2)))

            # stop moving
            code = generate_code(channel, unit, COMMAND_HALT)
            unit[1] += 1
            await _run_db(self.db.set_unit, unit, test)
            await self.write([code])
            return

        unit[1] += 1

        # append the release button code
        #codes.append(generate_code(channel, unit, 0))
        #unit[1] += 1

        # Persist the counter before queueing: once a code may reach the
        # motor, its rolling-code value must never be reused, even if
        # queueing fails part-way through a multi-packet command.
        await _run_db(self.db.set_unit, unit, test)
        await self.write(codes)

    async def send(self, channel, cmd, test=False):
        """Serialize RF commands with database import/export operations."""
        async with self.operation_lock:
            un, ch = self._split_channel(channel)

            if not 1 <= ch <= 7 and ch != 15:
                _LOGGER.error("Channel must be in range of 1-7 or 15")
                return

            # device check implemented in BeckerCommunicator
            if un > 0:
                unit = await _run_db(self.db.get_unit, un)
                await self.run_codes(ch, unit, cmd, test)
            else:
                units = await _run_db(self.db.get_all_units)
                for unit in units:
                    await self.run_codes(ch, unit, cmd, test)

    async def move_up(self, channel):
        """
            Send the command to move up for a given channel.

            :param channel: the channel on which the shutter is listening
            :type channel: str
        """
        await self.send(channel, "UP")

    async def move_up_intermediate(self, channel):
        """
            Send the command to move up in the intermediate position for a given channel.

            :param channel: the channel on which the shutter is listening
            :type channel: str
        """
        await self.send(channel, "UP2")

    async def move_down(self, channel):
        """
            Sent the command to move down for a given channel.

            :param channel: the channel on which the shutter is listening
            :type channel: str
        """
        await self.send(channel, "DOWN")

    async def move_down_intermediate(self, channel):
        """
            Send the command to move down in the intermediate position for a given channel.

            :param channel: the channel on which the shutter is listening
            :type channel: str
        """
        await self.send(channel, "DOWN2")

    async def stop(self, channel):
        """
            Send the command to stop for a given channel.

            :param channel: the channel on which the shutter is listening
            :type channel: str
        """
        await self.send(channel, "HALT")

    async def pair(self, channel):
        """
            Initiate the pairing for a given channel.

            :param channel: the channel on which the shutter is listening
            :type channel: str
        """
        await self.send(channel, "TRAIN")

    async def list_units(self):
        """Return all configured units as a list."""
        async with self.operation_lock:
            return await _run_db(self.db.get_all_units)

    @staticmethod
    def _split_channel(channel):
        b = channel.split(':')
        if len(b) > 1:
            ch = int(b[1])
            un = int(b[0])
        else:
            ch = int(channel)
            un = 1
        return un, ch

    async def init_unconfigured_unit(self, channel, name=None):
        """Init unconfigured units in database and send init call"""
        # check if unit is configured
        un, ch = self._split_channel(channel)   # pylint: disable=unused-variable
        async with self.operation_lock:
            unit = await _run_db(self.db.get_unit, un)
            unconfigured = unit[2] == 0
            if unconfigured:
                _LOGGER.warning(
                    "Unit %s%s with channel %s not registered in database file %s!",
                    un,
                    " of " + name if name is not None else "",
                    channel,
                    self.db.filename,
                )
                # set the unit as configured
                unit[1] = randrange(10, 40, 1)
                unit[2] = 1
                await _run_db(self.db.set_unit, unit)
        if unconfigured:
            # send init call to sync with database (5 required for my Roto cover)
            for init_call_count in range(1,6):
                _LOGGER.debug(
                    "Init call to %s:%s #%d", un, 1, init_call_count)
                await self.stop(':'.join((str(un), '1')))
                # 0.5 to 0.9 seconds (works with my Roto cover)
                await asyncio.sleep(randrange(5, 10, 1) / 10)

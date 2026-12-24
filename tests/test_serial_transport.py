"""Tests of BeckerConnection against real ports (pseudo terminal and TCP)."""

from collections.abc import Generator
import os
import pty
import select
import socket
import time

import pytest

from custom_components.becker.pybecker.becker_helper import (
    BeckerConnection,
    BeckerConnectionError,
)


@pytest.fixture
def port() -> Generator[tuple[int, str]]:
    """Return the controlling end and the path of a pseudo terminal."""
    controller, worker = pty.openpty()
    yield controller, os.ttyname(worker)
    for fd in (controller, worker):
        try:
            os.close(fd)
        except OSError:
            pass


def _read(connection: BeckerConnection) -> bytes:
    """Read until data arrives."""
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        if data := connection.read():
            return data
        time.sleep(0.01)
    return b""


def test_read_and_write(port: tuple[int, str]) -> None:
    """Bytes pass unchanged and an idle read returns empty."""
    controller, path = port
    connection = BeckerConnection(path, strict=True)
    try:
        assert connection.read() == b""

        connection.write(b"\x020A\r\n\x03")
        assert select.select([controller], [], [], 2)[0]
        assert os.read(controller, 100) == b"\x020A\r\n\x03"

        os.write(controller, b"\x02FF\r\n\x03")
        assert _read(connection) == b"\x02FF\r\n\x03"
    finally:
        connection.close()
    assert not connection.is_open


def test_port_is_exclusive_until_closed(port: tuple[int, str]) -> None:
    """A second connection fails while the port is held and works afterwards."""
    connection = BeckerConnection(port[1], strict=True)
    try:
        with pytest.raises(BeckerConnectionError, match="Could not open"):
            BeckerConnection(port[1], strict=True)
    finally:
        connection.close()
    BeckerConnection(port[1], strict=True).close()


def test_unplugged_port_is_reported_closed(port: tuple[int, str]) -> None:
    """Losing the device closes the connection instead of raising."""
    connection = BeckerConnection(port[1], strict=True)
    os.close(port[0])
    assert connection.read() == b""
    assert not connection.is_open


def test_network_bridge_reconnects(socket_enabled: None) -> None:
    """A bridge that drops the connection is opened again."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(2)
        connection = BeckerConnection(
            f"127.0.0.1:{server.getsockname()[1]}", strict=True
        )
        try:
            sock = connection._connection._socket
            assert sock.getsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE)
            assert sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_KEEPIDLE) == 30

            peer, _ = server.accept()
            peer.sendall(b"abc")
            assert _read(connection) == b"abc"

            peer.close()
            deadline = time.monotonic() + 2
            while connection.is_open and time.monotonic() < deadline:
                connection.read()
            assert not connection.is_open

            connection.write(b"again")
            peer, _ = server.accept()
            with peer:
                peer.settimeout(2)
                assert peer.recv(100) == b"again"
        finally:
            connection.close()


@pytest.mark.parametrize("device", ["unknown://port", "socket://host-without-port"])
def test_unusable_url_raises_connection_error(device: str) -> None:
    """Unsupported URLs surface as a connection error in the config flow."""
    with pytest.raises(BeckerConnectionError):
        BeckerConnection(device, strict=True)

"""Tests for tincan: the transport-agnostic byte-pump and arg parsing.

The pump is exercised over socket.socketpair() ends, so no serial hardware --
and no pyserial -- is needed (tincan imports pyserial lazily). Run with:

    uv run --with pytest pytest
"""
import socket
import threading

import tincan


def _recv_n(sock, n, timeout=2.0):
    """Read exactly n bytes (or until close), with a timeout guard."""
    sock.settimeout(timeout)
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            break
        buf += chunk
    return buf


def _start_bridge(int_a, int_b):
    """Run bridge_session over two sockets in a daemon thread; return it."""
    t = threading.Thread(
        target=tincan.bridge_session,
        args=(tincan._SocketEndpoint(int_a), tincan._SocketEndpoint(int_b)),
        daemon=True,
    )
    t.start()
    return t


def test_pump_forwards_both_directions():
    c_ext, c_int = socket.socketpair()
    s_ext, s_int = socket.socketpair()
    t = _start_bridge(c_int, s_int)
    try:
        c_ext.sendall(b"ping")
        assert _recv_n(s_ext, 4) == b"ping"
        s_ext.sendall(b"pong!!")
        assert _recv_n(c_ext, 6) == b"pong!!"
    finally:
        for s in (c_ext, c_int, s_ext, s_int):
            s.close()
        t.join(timeout=2)
    assert not t.is_alive()


def test_pump_stops_when_a_side_closes():
    c_ext, c_int = socket.socketpair()
    s_ext, s_int = socket.socketpair()
    t = _start_bridge(c_int, s_int)
    c_ext.close()  # client hangs up -> EOF -> session should end
    t.join(timeout=2)
    assert not t.is_alive()
    for s in (c_int, s_ext, s_int):
        s.close()


def test_pump_handles_large_payload():
    c_ext, c_int = socket.socketpair()
    s_ext, s_int = socket.socketpair()
    t = _start_bridge(c_int, s_int)
    payload = bytes(range(256)) * 64  # 16 KiB, > BUFSIZE
    try:
        c_ext.sendall(payload)
        assert _recv_n(s_ext, len(payload)) == payload
    finally:
        for s in (c_ext, c_int, s_ext, s_int):
            s.close()
        t.join(timeout=2)


def test_defaults():
    a = tincan.parse_args([])
    assert a.device is None
    assert a.host == "127.0.0.1"
    assert a.port == 1977
    assert a.baud == 9600
    assert a.bytesize == 8
    assert a.parity == "N"
    assert a.stopbits == 1.0
    assert a.rtscts is False
    assert a.xonxoff is False
    assert a.once is False
    assert a.list is False
    assert a.quiet is False


def test_parity_is_uppercased():
    assert tincan.parse_args(["--parity", "e"]).parity == "E"


def test_flags_round_trip():
    a = tincan.parse_args(
        ["-d", "/dev/cu.x", "-p", "1234", "-b", "19200",
         "--bytesize", "7", "--stopbits", "2", "--rtscts", "--once", "-q"]
    )
    assert a.device == "/dev/cu.x"
    assert a.port == 1234
    assert a.baud == 19200
    assert a.bytesize == 7
    assert a.stopbits == 2.0
    assert a.rtscts is True
    assert a.once is True
    assert a.quiet is True

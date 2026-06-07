#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.9"
# dependencies = ["pyserial>=3.5"]
# ///
"""tincan -- a TCP <-> serial bridge.

Listen on a local TCP port and splice every byte to and from a serial device,
in both directions, raw and unframed. One TCP client at a time -- a serial line
is a single shared resource -- and when a client hangs up the bridge goes back
to listening so the session survives reconnects.

Run it directly (./tincan.py ...) or with `uv run tincan.py ...`; either way uv
supplies pyserial. `--help` lists every runtime option; the defaults give a
plain 9600 8N1 raw link bound to loopback.
"""
import argparse
import selectors
import socket
import sys

PROG = "tincan"
BUFSIZE = 4096


def _serial():
    """Import pyserial, exiting with a readable message if it isn't installed."""
    try:
        import serial
        return serial
    except ImportError:
        sys.exit(f"{PROG}: pyserial is required -- run via 'uv run' "
                 f"or 'pip install pyserial'")


def _list_ports():
    """Return serial.tools.list_ports (pyserial must be importable)."""
    _serial()
    from serial.tools import list_ports
    return list_ports


# --- the bridge core: two endpoints, spliced until one closes ---------------
#
# Each endpoint exposes fileno()/recv()/sendall() so the splice loop is
# transport-agnostic. recv() is only ever called after select() reports the
# fd readable, so it never blocks waiting for data.

class _SocketEndpoint:
    """One side of the bridge backed by a TCP socket."""

    def __init__(self, sock):
        self.sock = sock

    def fileno(self):
        return self.sock.fileno()

    def recv(self):
        # Post-select, so this returns promptly. An empty result is a genuine
        # EOF: the peer closed the connection.
        data = self.sock.recv(BUFSIZE)
        if not data:
            raise EOFError
        return data

    def sendall(self, data):
        self.sock.sendall(data)


class _SerialEndpoint:
    """One side of the bridge backed by a pyserial device opened timeout=0."""

    def __init__(self, ser):
        self.ser = ser

    def fileno(self):
        return self.ser.fileno()

    def recv(self):
        # timeout=0 -> hand back whatever is buffered, possibly b'' (a spurious
        # readable, not EOF). A device that vanishes raises OSError, which we
        # let propagate so the caller can treat it as fatal.
        return self.ser.read(BUFSIZE)

    def sendall(self, data):
        self.ser.write(data)


def bridge_session(a, b):
    """Splice endpoints `a` and `b` until one side's peer closes.

    Returns normally on EOF (a client hanging up). Anything else -- e.g. the
    serial device disappearing -- propagates to the caller.
    """
    sel = selectors.DefaultSelector()
    sel.register(a.fileno(), selectors.EVENT_READ, a)
    sel.register(b.fileno(), selectors.EVENT_READ, b)
    try:
        while True:
            for key, _ in sel.select():
                src = key.data
                dst = b if src is a else a
                data = src.recv()
                if data:
                    dst.sendall(data)
    except EOFError:
        return
    finally:
        sel.close()


# --- serial / TCP setup -----------------------------------------------------

def open_serial(args):
    """Open the configured serial device for raw, non-blocking reads."""
    serial = _serial()
    bytesize = {5: serial.FIVEBITS, 6: serial.SIXBITS,
                7: serial.SEVENBITS, 8: serial.EIGHTBITS}[args.bytesize]
    parity = {"N": serial.PARITY_NONE, "E": serial.PARITY_EVEN,
              "O": serial.PARITY_ODD, "M": serial.PARITY_MARK,
              "S": serial.PARITY_SPACE}[args.parity]
    stopbits = {1.0: serial.STOPBITS_ONE, 1.5: serial.STOPBITS_ONE_POINT_FIVE,
                2.0: serial.STOPBITS_TWO}[args.stopbits]
    return serial.Serial(
        port=args.device, baudrate=args.baud,
        bytesize=bytesize, parity=parity, stopbits=stopbits,
        rtscts=args.rtscts, xonxoff=args.xonxoff, dsrdtr=False,
        timeout=0,
    )


def open_listener(host, port):
    """Bind and listen on host:port (SO_REUSEADDR so relisten is instant)."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(1)
    return srv


def usable_ports():
    """Candidate serial ports, minus the always-present macOS noise nodes."""
    out = []
    for p in _list_ports().comports():
        low = (p.device or "").lower()
        if "bluetooth" in low or "debug" in low:
            continue
        out.append(p)
    return out


def autodetect_device(err):
    """Pick the sole serial port, or exit asking the caller to choose one."""
    ports = usable_ports()
    if len(ports) == 1:
        return ports[0].device
    if not ports:
        err("no serial ports found -- plug a device in or pass --device")
    else:
        err("multiple serial ports found -- choose one with --device "
            "(or run --list):")
        for p in sorted(ports, key=lambda x: x.device):
            err(f"  {p.device}  {(p.description or '').strip()}".rstrip())
    sys.exit(2)


def print_port_list():
    """Print every serial port (device, description, hwid), tab-separated."""
    ports = sorted(_list_ports().comports(), key=lambda p: p.device)
    if not ports:
        print("no serial ports found")
        return
    for p in ports:
        print(f"{p.device}\t{p.description or '?'}\t{p.hwid or '?'}")


def parse_args(argv=None):
    p = argparse.ArgumentParser(
        prog=PROG,
        description="Bridge a TCP port to a serial device, both directions, raw.",
    )
    p.add_argument("-d", "--device",
                   help="serial device path (auto-detected if omitted)")
    p.add_argument("--host", default="127.0.0.1",
                   help="TCP bind address (default: 127.0.0.1)")
    p.add_argument("-p", "--port", type=int, default=1977,
                   help="TCP listen port (default: 1977)")
    p.add_argument("-b", "--baud", type=int, default=9600,
                   help="baud rate (default: 9600)")
    p.add_argument("--bytesize", type=int, choices=[5, 6, 7, 8], default=8,
                   help="data bits (default: 8)")
    p.add_argument("--parity", type=str.upper, choices=["N", "E", "O", "M", "S"],
                   default="N", help="parity (default: N)")
    p.add_argument("--stopbits", type=float, choices=[1, 1.5, 2], default=1.0,
                   help="stop bits (default: 1)")
    p.add_argument("--rtscts", action="store_true",
                   help="enable RTS/CTS hardware flow control")
    p.add_argument("--xonxoff", action="store_true",
                   help="enable XON/XOFF software flow control")
    p.add_argument("--once", action="store_true",
                   help="handle a single client, then exit")
    p.add_argument("--list", action="store_true",
                   help="list available serial ports and exit")
    p.add_argument("-q", "--quiet", action="store_true",
                   help="suppress status output (errors still go to stderr)")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)

    def log(msg):
        if not args.quiet:
            print(f"{PROG}: {msg}", file=sys.stderr, flush=True)

    def err(msg):
        print(f"{PROG}: {msg}", file=sys.stderr, flush=True)

    if args.list:
        print_port_list()
        return 0

    device = args.device or autodetect_device(err)
    args.device = device

    try:
        ser = open_serial(args)
    except (OSError, ValueError) as e:
        err(f"cannot open serial device {device!r}: {e}")
        return 1

    try:
        srv = open_listener(args.host, args.port)
    except OSError as e:
        ser.close()
        err(f"cannot listen on {args.host}:{args.port}: {e}")
        return 1

    framing = f"{args.bytesize}{args.parity}{args.stopbits:g}"
    log(f"tcp://{args.host}:{args.port}  <->  {device} @ {args.baud} {framing}")

    serial_ep = _SerialEndpoint(ser)
    status = 0
    try:
        while True:
            log("listening -- waiting for a client...")
            client, addr = srv.accept()
            log(f"client connected from {addr[0]}:{addr[1]}")
            try:
                bridge_session(_SocketEndpoint(client), serial_ep)
            finally:
                client.close()
            log("client disconnected")
            if args.once:
                break
    except KeyboardInterrupt:
        log("interrupted -- shutting down")
    except OSError as e:
        err(f"serial error: {e}")
        status = 1
    finally:
        srv.close()
        ser.close()
    return status


if __name__ == "__main__":
    sys.exit(main())

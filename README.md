# tincan

A tiny TCP-to-serial bridge. Two cans and a string.

`tincan` listens on a TCP port and splices every byte to and from a serial
device, in both directions, raw and unframed. Any program that speaks TCP can
then talk to a serial device as if it were a network socket, and the same
client code drives a networked endpoint or a physical serial line with no
change.

It's a single self-contained Python script: pyserial for the serial side,
the standard library for everything else. No external processes.

## Requirements

- Python 3.9+
- [pyserial](https://pyserial.readthedocs.io/), installed automatically when
  run via [uv](https://docs.astral.sh/uv/); otherwise `pip install pyserial`.

## Usage

The script carries its own dependency metadata, so the simplest way to run it
is with uv, no virtualenv, no install step:

```sh
uv run tincan.py -d /dev/cu.usbserial-1420 -p 1977
```

Or make it executable and let the shebang pull pyserial for you:

```sh
./tincan.py -d /dev/cu.usbserial-1420
```

Or the plain way, with pyserial already on the system:

```sh
pip install pyserial
python3 tincan.py -d /dev/ttyUSB0
```

With no `-d`, tincan auto-detects the serial port when exactly one is present:

```sh
uv run tincan.py                 # auto-detect device, listen on 127.0.0.1:1977
uv run tincan.py --list          # show every serial port it can see
```

Then point any TCP client at it:

```sh
nc 127.0.0.1 1977
```

## Options

| Flag | Default | Description |
|------|---------|-------------|
| `-d`, `--device DEV` | auto-detect | serial device path |
| `--host HOST` | `127.0.0.1` | TCP bind address (use `0.0.0.0` to expose) |
| `-p`, `--port PORT` | `1977` | TCP listen port |
| `-b`, `--baud BAUD` | `9600` | baud rate |
| `--bytesize {5,6,7,8}` | `8` | data bits |
| `--parity {N,E,O,M,S}` | `N` | parity |
| `--stopbits {1,1.5,2}` | `1` | stop bits |
| `--rtscts` | off | RTS/CTS hardware flow control |
| `--xonxoff` | off | XON/XOFF software flow control |
| `--once` | off | handle a single client, then exit |
| `--list` | - | list available serial ports and exit |
| `-q`, `--quiet` | off | suppress status output (errors still go to stderr) |

The defaults give a plain **9600 8N1, raw, no flow control** link bound to
loopback.

## Behavior

- **One client at a time.** A serial line is a single shared resource, so
  tincan serves one TCP connection at a time.
- **Relisten on disconnect.** When a client hangs up, tincan goes back to
  listening, so a session survives reconnects. `--once` exits instead.
- **Loopback by default.** It binds `127.0.0.1`. Pass `--host 0.0.0.0` to
  accept connections from other machines, but there is no authentication and
  no encryption, so only do that on a network you trust.
- **Raw passthrough.** No framing, no translation, no echo. Bytes in, bytes
  out, both directions.

## Tests

```sh
uv run --with pytest pytest
```

The tests exercise the byte-pump over socket pairs and the argument parser, so
they need no serial hardware (and no pyserial).

## License

MIT. See [LICENSE](LICENSE).

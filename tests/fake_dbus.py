"""A private D-Bus bus with a fake notification server, for running the real ``gdbus``.

``private_bus`` starts its own ``dbus-daemon`` from a config written here (an abstract socket with
a random name, no service activation, nothing included from the system), so no test reaches the
desktop's session bus or a real notification server. ``FakeNotifications`` speaks just enough of
the D-Bus wire protocol, in pure Python, to own ``org.freedesktop.Notifications``, answer
``Introspect`` (``gdbus call`` reads the argument types from it) and record each ``Notify``.
Little-endian only, like the machines the tests run on.
"""

from __future__ import annotations

import os
import socket
import struct
import subprocess
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path

NAME = "org.freedesktop.Notifications"
PATH = "/org/freedesktop/Notifications"
INTROSPECTABLE = "org.freedesktop.DBus.Introspectable"
XML = f"""<node><interface name="{NAME}"><method name="Notify">
<arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/>
<arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="as" direction="in"/>
<arg type="a{{sv}}" direction="in"/><arg type="i" direction="in"/>
<arg type="u" direction="out"/></method></interface></node>"""
CONFIG = """<busconfig><listen>{listen}</listen><auth>EXTERNAL</auth>
<policy context="default"><allow send_destination="*"/><allow receive_sender="*"/>
<allow own="*"/></policy></busconfig>"""
ALIGN = {"y": 1, "g": 1, "v": 1, "b": 4, "i": 4, "u": 4, "s": 4, "o": 4, "a": 4, "(": 8, "{": 8}
CALL, RETURN, ERROR = 1, 2, 3


def split_type(sig: str) -> tuple[str, str]:
    """The first complete type in ``sig``, and the rest."""
    if sig[0] == "a":
        inner, rest = split_type(sig[1:])
        return "a" + inner, rest
    if sig[0] not in "({":
        return sig[0], sig[1:]
    depth = 0
    for i, char in enumerate(sig):
        depth += char in "({"
        depth -= char in ")}"
        if depth == 0:
            return sig[: i + 1], sig[i + 1 :]
    raise ValueError(sig)


def types(sig: str) -> list[str]:
    found = []
    while sig:
        first, sig = split_type(sig)
        found.append(first)
    return found


class Reader:
    """Values as Python ones; a variant reads as ``(signature, value)``."""

    def __init__(self, data: bytes, pos: int = 0) -> None:
        self.data, self.pos = data, pos

    def _take(self, fmt: str):
        (value,) = struct.unpack_from("<" + fmt, self.data, self.pos)
        self.pos += struct.calcsize(fmt)
        return value

    def _text(self, size: int) -> str:
        text = self.data[self.pos : self.pos + size].decode()
        self.pos += size + 1
        return text

    def read(self, sig: str):
        code = sig[0]
        self.pos += -self.pos % ALIGN[code]
        simple = {"y": "B", "u": "I", "i": "i"}
        if code in simple:
            return self._take(simple[code])
        if code == "b":
            return bool(self._take("I"))
        if code in "so":
            return self._text(self._take("I"))
        if code == "g":
            return self._text(self._take("B"))
        if code == "v":
            inner = self.read("g")
            return inner, self.read(inner)
        if code == "a":
            return self._array(sig[1:])
        return tuple(self.read(t) for t in types(sig[1:-1]))

    def _array(self, element: str):
        end = self._take("I")
        self.pos += -self.pos % ALIGN[element[0]]
        end += self.pos
        items = []
        while self.pos < end:
            items.append(self.read(element))
        return dict(items) if element[0] == "{" else items


class Writer:
    def __init__(self) -> None:
        self.buf = bytearray()

    def pad(self, size: int) -> None:
        self.buf += bytes(-len(self.buf) % size)

    def write(self, sig: str, value) -> None:
        code = sig[0]
        self.pad(ALIGN[code])
        simple = {"y": "B", "u": "I", "i": "i", "b": "I"}
        if code in simple:
            self.buf += struct.pack("<" + simple[code], int(value))
        elif code in "sog":
            data = value.encode()
            self.buf += struct.pack("<B" if code == "g" else "<I", len(data)) + data + b"\0"
        elif code == "v":
            self.write("g", value[0])
            self.write(value[0], value[1])
        elif code == "a":
            self._array(sig[1:], value)
        else:
            for inner, item in zip(types(sig[1:-1]), value, strict=True):
                self.write(inner, item)

    def _array(self, element: str, value) -> None:
        at = len(self.buf)
        self.buf += bytes(4)
        self.pad(ALIGN[element[0]])
        start = len(self.buf)
        for item in value.items() if isinstance(value, dict) else value:
            self.write(element, item)
        struct.pack_into("<I", self.buf, at, len(self.buf) - start)


def message(kind: int, serial: int, fields: dict[int, tuple[str, object]], sig="", body=()):
    """One message; ``fields`` by header code (1 path, 2 interface, 3 member, ...)."""
    out = Writer()
    for inner, value in zip(types(sig), body, strict=True):
        out.write(inner, value)
    if sig:
        fields = {**fields, 8: ("g", sig)}
    head = Writer()
    head.buf += struct.pack("<cBBBII", b"l", kind, 0, 1, len(out.buf), serial)
    head.write("a(yv)", [(code, field) for code, field in fields.items()])
    head.pad(8)
    return bytes(head.buf + out.buf)


class FakeNotifications:
    """Owns ``org.freedesktop.Notifications`` on ``address`` and records each ``Notify``."""

    def __init__(self, address: str) -> None:
        self.calls: list[tuple] = []
        self._serial = 0
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.settimeout(10)
        self._sock.connect(_socket_path(address))
        self._authenticate()
        self._call_bus("Hello")
        self._call_bus("RequestName", "su", (NAME, 4))  # 4: do not queue
        self._sock.settimeout(None)
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._sock.close()

    def _authenticate(self) -> None:
        uid = str(os.getuid()).encode().hex().encode()
        self._sock.sendall(b"\0AUTH EXTERNAL " + uid + b"\r\n")
        if not self._sock.recv(4096).startswith(b"OK"):
            raise ConnectionError("the private bus refused us")
        self._sock.sendall(b"BEGIN\r\n")

    def _send(self, kind: int, fields: dict, sig: str = "", body=()) -> int:
        self._serial += 1
        self._sock.sendall(message(kind, self._serial, fields, sig, body))
        return self._serial

    def _call_bus(self, member: str, sig: str = "", body=()) -> None:
        bus = {1: ("o", "/org/freedesktop/DBus"), 2: ("s", "org.freedesktop.DBus")}
        fields = {**bus, 3: ("s", member), 6: ("s", "org.freedesktop.DBus")}
        serial = self._send(CALL, fields, sig, body)
        while True:  # skip the signals the bus sends meanwhile
            kind, _, fields, _ = self._receive()
            if kind in (RETURN, ERROR) and fields.get(5, (None, None))[1] == serial:
                return

    def _receive(self) -> tuple[int, int, dict, list]:
        """(type, serial, header fields, body) of the next message."""
        head = self._exactly(16)
        if head[:1] != b"l":
            raise ConnectionError("a big-endian message: not supported here")
        body_size, serial, fields_size = struct.unpack_from("<III", head, 4)
        data = head + self._exactly(fields_size + -(16 + fields_size) % 8 + body_size)
        reader = Reader(data, 12)
        fields = dict(reader.read("a(yv)"))
        reader.pos += -reader.pos % 8
        sig = fields.get(8, ("g", ""))[1]
        return head[1], serial, fields, [reader.read(t) for t in types(sig)]

    def _exactly(self, size: int) -> bytes:
        data = b""
        while len(data) < size:
            chunk = self._sock.recv(size - len(data))
            if not chunk:
                raise ConnectionError("the private bus went away")
            data += chunk
        return data

    def _serve(self) -> None:
        try:
            while True:
                kind, serial, fields, body = self._receive()
                if kind == CALL:
                    self._answer(serial, fields, body)
        except OSError:
            return  # closed

    def _answer(self, serial: int, fields: dict, body: list) -> None:
        reply = {5: ("u", serial), 6: ("s", fields[7][1])}
        member, interface = fields[3][1], fields.get(2, ("s", ""))[1]
        if interface == INTROSPECTABLE and member == "Introspect":
            self._send(RETURN, reply, "s", (XML,))
        elif interface == NAME and member == "Notify":
            self.calls.append(tuple(body))
            self._send(RETURN, reply, "u", (40 + len(self.calls),))
        else:
            reply[4] = ("s", "org.freedesktop.DBus.Error.UnknownMethod")
            self._send(ERROR, reply, "s", (f"no {interface}.{member} here",))


def _socket_path(address: str) -> str:
    """``unix:abstract=NAME,guid=...`` as a socket address (Linux abstract namespace)."""
    first = address.split(";")[0]
    if not first.startswith("unix:"):
        raise ValueError(address)
    keys = dict(part.split("=", 1) for part in first[5:].split(","))
    if "abstract" in keys:
        return "\0" + keys["abstract"]
    return keys["path"]


@contextmanager
def private_bus(directory: Path):
    """A dbus-daemon of our own; yields its address (never the desktop's session bus)."""
    name = f"opticfilm-test-{uuid.uuid4().hex}"
    config = directory / "bus.conf"
    config.write_text(CONFIG.format(listen=f"unix:abstract={name}"))
    daemon = subprocess.Popen(
        ["dbus-daemon", f"--config-file={config}", "--nofork", "--print-address=1"],
        stdout=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin")},
        text=True,
    )
    try:
        address = daemon.stdout.readline().strip()
        if name not in address:
            raise RuntimeError(f"the private bus did not start: {address!r}")
        yield address
    finally:
        daemon.terminate()
        daemon.wait(10)

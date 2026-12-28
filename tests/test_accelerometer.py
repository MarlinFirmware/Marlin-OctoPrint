import logging
import os
import threading

import pytest
from accelerometer import CHECK_PACKETS, LEASE_SECS, AccelerometerReader, is_known_board, looks_like_accelerometer, same_port

SAMPLE = bytes([0xFF, 1, 2, 3, 4, 5])
RATE = bytes([0xFE, 0x52, 0x80, 0x0C, 0x7F, 0xF3])


class FakePort:
    def __init__(self, chunks, clock=None, step=0.05):
        self.chunks, self.clock, self.step = list(chunks), clock, step
        self.closed = False

    def read(self, size):
        if self.clock:
            self.clock.now += self.step
        chunk = self.chunks.pop(0) if self.chunks else b""
        if isinstance(chunk, Exception):
            raise chunk
        return chunk

    def close(self):
        self.closed = True


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


def run(chunks, step=0.05, on_data=None):
    """Read until the reader stops by itself. Returns (reader, data, states, port)."""
    clock, data, states, done = Clock(), [], [], threading.Event()
    port = FakePort(chunks, clock, step)

    def on_state():
        states.append(reader.as_dict())
        if not reader.running:
            done.set()

    reader = AccelerometerReader(lambda name: port, on_data or data.append, on_state, logging.getLogger("t"), clock)
    reader.start("/dev/ttyACM0")
    assert done.wait(5)
    return reader, data, states, port


def test_looks_like_accelerometer():
    assert looks_like_accelerometer(SAMPLE * CHECK_PACKETS)
    assert looks_like_accelerometer(b"\x01\x02" + RATE + SAMPLE * CHECK_PACKETS)
    assert not looks_like_accelerometer(SAMPLE * (CHECK_PACKETS - 1))
    assert not looks_like_accelerometer(b"echo: ok T:21.0 /0.0 B:20.5\n" * 20)
    assert not looks_like_accelerometer(b"")


def test_known_boards():
    assert is_known_board(0x2E8A, 0x000A) and is_known_board(0x0483, 0x5740)
    assert not is_known_board(0x1A86, 0x7523) and not is_known_board(0x0483, 0x374B) and not is_known_board(None, None)


def test_passes_data_on_and_reports_unplugging():
    block = SAMPLE * 160
    reader, data, states, port = run([block, block, block, OSError("device disconnected")])
    assert states[0] == {"port": "/dev/ttyACM0", "running": True, "error": None}
    assert data == [block, block]  # the first one was for the check
    assert states[-1]["error"] == "device disconnected" and not states[-1]["running"]
    assert port.closed


def test_not_an_accelerometer():
    reader, data, states, port = run([b"start\necho: Marlin 2.1.3\n"])
    assert reader.error == "not-accelerometer" and data == [] and port.closed


def test_no_data():
    assert run([])[0].error == "no-data"
    assert run([SAMPLE * 160, SAMPLE * 160])[0].error == "no-data"  # went silent later


def test_stops_when_the_browser_is_gone():
    reader, data, states, port = run([SAMPLE * 160] * 100, step=1.0)
    assert reader.error is None and port.closed
    assert LEASE_SECS - 2 <= len(data) <= LEASE_SECS + 1


def test_stop():
    class Endless(FakePort):
        def read(self, size):
            return SAMPLE * 160

    port, started = Endless([]), threading.Event()
    reader = AccelerometerReader(lambda name: port, lambda d: started.set(), lambda: None, logging.getLogger("t"))
    reader.start("a")
    assert started.wait(5)
    reader.stop()
    assert port.closed and not reader.running and reader.error is None


def test_restart_reports_only_the_new_one():
    class Endless(FakePort):
        def read(self, size):
            return SAMPLE * 160

    states, ports, running = [], [], threading.Event()

    def open_port(name):
        ports.append(Endless([]))
        return ports[-1]

    def on_state():
        states.append((reader.port, reader.running))
        running.set()

    reader = AccelerometerReader(open_port, lambda d: None, on_state, logging.getLogger("t"))
    for name in ("a", "b"):
        running.clear()
        reader.start(name)
        assert running.wait(5)
    assert states == [("a", True), ("b", True)]
    assert ports[0].closed and not ports[1].closed
    reader.stop()
    assert states[-1] == ("b", False) and ports[1].closed


def test_open_error():
    def fail(name):
        raise OSError("Permission denied")

    done = threading.Event()
    reader = AccelerometerReader(fail, None, done.set, logging.getLogger("t"))
    reader.start("a")
    assert done.wait(5) and reader.error == "Permission denied"


def test_same_port(tmp_path):
    port, link = tmp_path / "ttyACM0", tmp_path / "usb-printer"
    port.write_text("")
    os.symlink(str(port), str(link))
    assert same_port(str(port), str(link)) and same_port(str(port), str(port))
    assert not same_port(str(port), str(tmp_path / "ttyACM1"))
    assert not same_port(str(port), None) and not same_port("", "")

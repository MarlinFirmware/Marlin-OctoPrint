# coding=utf-8
"""
Reads a USB accelerometer on the OctoPrint host for the Marlin USB Resonance Tester.

The board runs the tester's firmware (https://github.com/dbuezas/usb-Input-shaper-calibrator), which
sends 6-byte packets: 0xFF and a sample, or 0xFE and the sample rate. The bytes go to the tester as
they are, so this only checks that they look right.

No OctoPrint imports here, so it can be tested with plain pytest.
"""

import os
import threading
import time

BAUD_RATE = 230400
PACKET_SIZE = 6
MARKERS = (0xFF, 0xFE)
CHECK_PACKETS = 20  # packets in a row that prove it's an accelerometer
CHECK_SECS = 3  # how long it gets to send them
CHUNK_SIZE = 960  # 160 samples, 50 ms at 3200 Hz
READ_TIMEOUT_SECS = 0.05
LEASE_SECS = 30  # stop when the browser hasn't asked to go on for this long

# USB IDs of boards the tester has firmware for: RP2040, STM32 virtual COM port.
# Many printers have the same ones, so they only sort the list: never pick a port by its ID.
KNOWN_USB_IDS = ((0x2E8A, None), (0x0483, 0x5740))


def is_known_board(vid, pid):
    return any(vid == v and p in (None, pid) for v, p in KNOWN_USB_IDS)


def same_port(a, b):
    """True if both name the same port, also through a link such as /dev/serial/by-id/..."""
    return bool(a and b) and os.path.realpath(a) == os.path.realpath(b)


def looks_like_accelerometer(data):
    """True if the data has CHECK_PACKETS packets in a row."""
    span = PACKET_SIZE * CHECK_PACKETS
    for start in range(min(PACKET_SIZE, max(0, len(data) - span + 1))):
        if all(data[i] in MARKERS for i in range(start, start + span, PACKET_SIZE)):
            return True
    return False


class AccelerometerReader:
    """
    Reads one port at a time in a thread.

    open_port(port) returns an open serial port. on_data(bytes) gets the data and on_state() is called
    when as_dict() changed. Both are called from the reader thread.
    """

    def __init__(self, open_port, on_data, on_state, logger, clock=time.monotonic):
        self._open_port = open_port
        self._on_data = on_data
        self._on_state = on_state
        self._logger = logger
        self._clock = clock
        self._lock = threading.Lock()
        self._thread = None
        self._stop = threading.Event()
        self._lease = 0
        self.port = None
        self.running = False
        self.error = None

    def as_dict(self):
        return {"port": self.port, "running": self.running, "error": self.error}

    def start(self, port):
        with self._lock:
            old, old_stop = self._thread, self._stop
            self._stop = threading.Event()  # before stopping the old thread, so it doesn't report that
            old_stop.set()
            if old:
                old.join(5)
            self.port, self.running, self.error = port, False, None
            self.keep()
            self._thread = threading.Thread(
                target=self._run, args=(port, self._stop), name="marlin-accelerometer", daemon=True
            )
            self._thread.start()

    def keep(self):
        """The browser is still using the data."""
        self._lease = self._clock() + LEASE_SECS

    def stop(self):
        with self._lock:
            thread = self._thread
            self._thread = None
            self._stop.set()
        if thread and thread is not threading.current_thread():
            thread.join(5)

    def _run(self, port, stop):
        error = None
        device = None
        try:
            device = self._open_port(port)
            error = self._read(device, stop)
        except Exception as exc:  # serial errors differ by platform and URL handler
            if not stop.is_set():
                self._logger.warning("Accelerometer on %s: %s", port, exc)
                error = str(exc) or type(exc).__name__
        finally:
            if device is not None:
                try:
                    device.close()
                except Exception:
                    self._logger.debug("Could not close %s", port, exc_info=True)
            if self._stop is stop:  # not replaced by a new start
                self.running, self.error = False, error
                self._on_state()

    def _read(self, device, stop):
        """Pass on the data until stopped. Returns an error text, or None."""
        head = b""
        deadline = self._clock() + CHECK_SECS
        while not stop.is_set():
            data = device.read(CHUNK_SIZE)
            now = self._clock()
            if not self.running:
                head = (head + data)[-2 * CHUNK_SIZE :]
                if looks_like_accelerometer(head):
                    self.running = True
                    self._on_state()
                elif now > deadline:
                    return "no-data" if not head else "not-accelerometer"
                continue
            if data:
                deadline = now + CHECK_SECS
                self._on_data(data)
            elif now > deadline:
                return "no-data"
            if now > self._lease:
                self._logger.info("Stopped reading the accelerometer: the browser is gone")
                return None
        return None

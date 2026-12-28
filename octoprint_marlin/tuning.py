# coding=utf-8
"""
Input shaping on the connected printer: read its settings, set new shapers, and pass on the data of a
USB accelerometer on the OctoPrint host (OctoPrint glue).

shaping.py has the G-code and the checks. Reading sends a few G-codes and collects the replies in a
thread; the UI gets {"type": "shaping", "shaping": {...}} plugin messages (see as_dict), only for
users with the SETTINGS permission.

accelerometer.py reads the accelerometer. The UI gets {"type": "accel", "accel": {...}} when its state
changes and {"type": "accel_data", "data": <base64>} about 20 times a second, and passes them to the
resonance tester's window.
"""

import base64
import threading

from . import shaping
from .accelerometer import BAUD_RATE, READ_TIMEOUT_SECS, AccelerometerReader, is_known_board, same_port
from .installer import UserError

REPLY_TIMEOUT_SECS = 15
MAX_LINES = 1000

ACCEL_ERRORS = {
    "no-data": "The accelerometer sends no data",
    "not-accelerometer": "This port doesn't send accelerometer data. Is the board flashed with the tester's firmware?",
}


def _open_serial(port):
    import serial  # comes with OctoPrint

    kwargs = {"baudrate": BAUD_RATE, "timeout": READ_TIMEOUT_SECS}
    if "://" not in port:
        kwargs["exclusive"] = True  # so OctoPrint can't take it for a printer meanwhile
    return serial.serial_for_url(port, **kwargs)


class HostAccelerometer:
    def __init__(self, plugin):
        self._plugin = plugin
        self._reader = AccelerometerReader(_open_serial, self._on_data, self._push, plugin._logger)

    def as_dict(self):
        state = self._reader.as_dict()
        state["error"] = ACCEL_ERRORS.get(state["error"], state["error"])
        return state

    def _push(self):
        self._plugin._send_message({"type": "accel", "accel": self.as_dict()}, settings_only=True)

    def _on_data(self, data):
        message = {"type": "accel_data", "data": base64.b64encode(data).decode("ascii")}
        self._plugin._send_message(message, settings_only=True)

    def ports(self):
        """Ports an accelerometer can be on, likely ones first, and the one chosen last time."""
        from serial.tools import list_ports

        chosen = self._plugin._settings.get(["accelerometer_port"]) or ""
        printer_port, _ = self._plugin._installer.serial_connection()
        ports = [
            {"port": p.device, "label": "{} ({})".format(p.device, p.description), "known": is_known_board(p.vid, p.pid)}
            for p in list_ports.comports()
            if not same_port(p.device, printer_port) and p.vid is not None
        ]
        ports.sort(key=lambda p: (not p["known"], p["port"]))
        if chosen and not same_port(chosen, printer_port) and chosen not in [p["port"] for p in ports]:
            ports.append({"port": chosen, "label": chosen, "known": False})
        return {"ports": ports, "chosen": chosen}

    def start(self, port):
        if port not in [p["port"] for p in self.ports()["ports"]]:
            raise UserError("This port isn't available")
        if port != self._plugin._settings.get(["accelerometer_port"]):
            self._plugin._settings.set(["accelerometer_port"], port)
            self._plugin._settings.save()
        self._reader.start(port)

    def keep(self):
        self._reader.keep()

    def stop(self):
        self._reader.stop()


class ShaperTuning:
    def __init__(self, plugin):
        self._plugin = plugin
        self._logger = plugin._logger
        self._lock = threading.Lock()
        self._lines = None  # replies being collected, or None
        self._done = threading.Event()
        self._reading = False
        self._profile = None
        self._report = None
        self._error = None

    def as_dict(self):
        return {
            "profile": self._profile,
            "reading": self._reading,
            "report": self._report,
            "shapers": shaping.available_shapers(self._report),
            "error": self._error,
        }

    def _push(self):
        self._plugin._send_message({"type": "shaping", "shaping": self.as_dict()}, settings_only=True)

    def on_disconnected(self):
        """Forget the settings: the next printer, or this one after an update, may differ."""
        self._report = self._profile = self._error = None
        self._done.set()
        self._push()

    def on_received(self, comm, line, *args, **kwargs):
        """octoprint.comm.protocol.gcode.received hook. Runs for every line, so it only collects."""
        lines = self._lines
        if lines is not None and line:
            if len(lines) < MAX_LINES:
                lines.append(line)
            if shaping.END_MARK in line:
                self._done.set()
        return line

    def _check_ready(self, profile_id):
        printer = self._plugin._printer
        if profile_id != self._plugin._connected_profile_id() or not printer.is_operational():
            raise UserError("Connect to this printer first")
        if printer.is_printing() or printer.is_paused() or printer.is_pausing() or printer.is_cancelling():
            raise UserError("Not while printing")

    def read(self, profile_id, first=()):
        """Read the input shaping settings, after sending the 'first' commands."""
        self._check_ready(profile_id)
        with self._lock:
            if self._reading:
                raise UserError("Already reading the settings")
            self._reading = True
        self._profile, self._error = profile_id, None
        self._done.clear()
        self._lines = []
        self._push()
        threading.Thread(target=self._read, args=(tuple(first),), name="marlin-shaping", daemon=True).start()

    def _read(self, first):
        report = error = None
        try:
            self._plugin._printer.commands(list(first + shaping.READ_COMMANDS), tags={"plugin:marlin"})
            if not self._done.wait(REPLY_TIMEOUT_SECS):
                error = "The printer didn't answer in time"
            else:
                report = shaping.parse_report(self._lines)
        except Exception as exc:
            self._logger.exception("Could not read the input shaping settings")
            error = "{}: {}".format(type(exc).__name__, exc)
        finally:
            self._lines = None
            if self._profile is not None:  # still connected
                self._report, self._error = report, error
            self._reading = False
            self._push()

    def plan(self, profile_id, results, enable_ftm=False, save=False):
        report = self._report if profile_id == self._profile else None
        if not report:
            raise UserError("Read the settings from the printer first")
        try:
            clean = shaping.clean_results(results, (report["ftm"] or {}).get("fs"))
        except ValueError as exc:
            raise UserError(str(exc))
        return shaping.plan(clean, report, enable_ftm=enable_ftm, save=save)

    def apply(self, profile_id, results, enable_ftm=False, save=False):
        """Send the G-code for these shapers, then read the settings again to show what the printer has."""
        commands = self.plan(profile_id, results, enable_ftm, save)["commands"]
        if not commands:
            raise UserError("This printer can't use these shapers")
        self._logger.info("Setting input shapers: %s", "; ".join(commands))
        self.read(profile_id, first=commands)

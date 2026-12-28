# coding=utf-8
"""
OctoPrint-Marlin

Tracks which Marlin version each printer (OctoPrint printer profile) runs and tells the user
when a newer Marlin release is available for it. See docs/ROADMAP.md for the plan.

  versions.py   version parsing, M115 interpretation, "what's newer for this printer"
  releases.py   GitHub release list, cached in the plugin data folder
  printers.py   per-profile records (firmware, version, detection, dismissed alerts, build)
  builds.py     MarlinBuilds catalog (prebuilt firmware), matching, download
  flashing.py   install methods and flashing tools (avrdude, ...)
  installer.py  OctoPrint glue for picking, downloading and flashing a build
  shaping.py    input shaping reports and G-code (M493, M593)
  accelerometer.py  reads a USB accelerometer on the OctoPrint host
  tuning.py     OctoPrint glue for reading and setting the input shapers, and for the accelerometer
"""

import os
import threading

import flask
import octoprint.plugin
from octoprint.access.permissions import Permissions
from octoprint.events import Events
from octoprint.util import RepeatedTimer

from .installer import Installer, UserError
from .printers import FIRMWARE_TYPES, PrinterStore
from .releases import ReleaseCache
from .shaping import DEFAULT_TESTER_URL, clean_tester_url
from .tuning import HostAccelerometer, ShaperTuning
from .versions import parse_firmware_name, parse_releases, parse_version, release_info, summarize

TIMER_INTERVAL_SECS = 15 * 60  # how often to see whether a release check is due


class MarlinPlugin(
    octoprint.plugin.StartupPlugin,
    octoprint.plugin.ShutdownPlugin,
    octoprint.plugin.SettingsPlugin,
    octoprint.plugin.AssetPlugin,
    octoprint.plugin.TemplatePlugin,
    octoprint.plugin.EventHandlerPlugin,
    octoprint.plugin.SimpleApiPlugin,
    octoprint.plugin.BlueprintPlugin,
):
    def __init__(self):
        self._store = None
        self._cache = None
        self._timer = None
        self._installer = None
        self._tuning = None
        self._accelerometer = None
        self._check_lock = threading.Lock()

    ##~~ StartupPlugin / ShutdownPlugin

    def on_after_startup(self):
        folder = self.get_plugin_data_folder()
        self._store = PrinterStore(os.path.join(folder, "printers.json"), logger=self._logger)
        self._cache = ReleaseCache(os.path.join(folder, "releases.json"), logger=self._logger)
        self._installer = Installer(self)
        self._tuning = ShaperTuning(self)
        self._accelerometer = HostAccelerometer(self)
        self._timer = RepeatedTimer(TIMER_INTERVAL_SECS, self._check_if_due, run_first=True, daemon=True)
        self._timer.start()
        self._logger.info(
            "Marlin plugin %s loaded: %d printer record(s), %d cached release(s)",
            self._plugin_version,
            len(self._store.all()),
            len(self._cache.releases),
        )

    def on_shutdown(self):
        if self._timer:
            self._timer.cancel()
        if self._accelerometer:
            self._accelerometer.stop()

    ##~~ SettingsPlugin

    def get_settings_defaults(self):
        # Bump get_settings_version() and add on_settings_migrate() whenever a stored key changes shape.
        # Per-printer records are not settings: see printers.py.
        return {
            "check_interval_hours": 24,
            "include_prereleases": False,
            "avrdude_path": "",  # empty: use the avrdude on PATH
            "resonance_tester_url": DEFAULT_TESTER_URL,
            # Hidden until the public tester can read an accelerometer through OctoPrint (docs/ROADMAP.md)
            "host_accelerometer": False,
            "accelerometer_port": "",  # the one used last; pyserial URLs (socket://...) work too
        }

    def get_settings_version(self):
        return 1

    def on_settings_save(self, data):
        if "check_interval_hours" in data:
            try:
                data["check_interval_hours"] = min(720, max(1, int(data["check_interval_hours"])))
            except (TypeError, ValueError):
                del data["check_interval_hours"]
        if "resonance_tester_url" in data:
            data["resonance_tester_url"] = clean_tester_url(data["resonance_tester_url"])
        result = octoprint.plugin.SettingsPlugin.on_settings_save(self, data)
        self._push_state()  # include_prereleases changes what is offered
        return result

    ##~~ AssetPlugin

    def get_assets(self):
        return {
            "js": ["js/marlin.js"],
            "css": ["css/marlin.css"],
            "less": ["less/marlin.less"],
        }

    ##~~ TemplatePlugin

    def get_template_configs(self):
        return [
            {"type": "settings", "custom_bindings": True},
            {"type": "tab", "name": "Marlin", "div": "marlin", "custom_bindings": True},  # URL #marlin
        ]

    def is_template_autoescaped(self):
        return True

    ##~~ EventHandlerPlugin

    def on_event(self, event, payload):
        if self._store is None:
            return
        if event == Events.FIRMWARE_DATA:
            # Fired by OctoPrint 1.x and 2.x after parsing the M115 reply: {"name": ..., "data": {...}}
            payload = payload or {}
            name, data = payload.get("name"), payload.get("data") or {}
            profile_id = self._current_profile_id()
            parsed = parse_firmware_name(name, data)
            rec = self._store.record_detection(profile_id, parsed, data)
            self._logger.info(
                "Profile %r reports %r: firmware=%s version=%s vendor=%s (recorded as %s %s, source %s)",
                profile_id, name, parsed["firmware"], parsed["version"], parsed["vendor"],
                rec["firmware"], rec["version"], rec["source"],
            )
            self._push_state()
        elif event == Events.PRINTER_PROFILE_DELETED:
            self._store.remove((payload or {}).get("identifier"))
            self._push_state()
        elif event in (
            Events.PRINTER_PROFILE_ADDED,
            Events.PRINTER_PROFILE_MODIFIED,
            Events.CONNECTED,
            Events.DISCONNECTED,
        ):
            if event == Events.DISCONNECTED and self._tuning:
                self._tuning.on_disconnected()
            self._push_state()

    ##~~ SimpleApiPlugin

    def get_api_commands(self):
        return {
            "set_version": ["profile", "firmware"],  # + optional "version", "build_date"
            "use_detected": ["profile"],
            "dismiss": ["profile"],  # + "tag"; empty/missing tag clears
            "check_now": [],
            # Firmware (see installer.py)
            "builds_releases": [],  # + optional "refresh"
            "builds_list": ["branch"],
            "builds_suggest": ["profile", "branch"],
            "select_build": ["profile", "branch", "config"],  # + "env" (None for 2.1.2.5-style builds)
            "clear_build": ["profile"],
            "download": ["profile"],
            "flash": ["profile", "method"],
            # Input shaping (see tuning.py); "results" as sent by the resonance tester
            "shaping_read": ["profile"],
            "shaping_plan": ["profile", "results"],  # + optional "enable_ftm", "save"
            "shaping_apply": ["profile", "results"],  # + optional "enable_ftm", "save"
            "accel_ports": [],
            "accel_start": ["port"],
            "accel_keep": [],  # sent while the data is used, else reading stops
            "accel_stop": [],
        }

    def is_api_protected(self):
        return True

    def on_api_get(self, request):
        if not Permissions.STATUS.can():
            flask.abort(403)
        return flask.jsonify(self._state(include_jobs=Permissions.SETTINGS.can()))

    def on_api_command(self, command, data):
        if not Permissions.SETTINGS.can():
            flask.abort(403)

        if command == "check_now":
            self._check_releases(force=True)
            return flask.jsonify(self._state())

        try:
            if command == "builds_releases":
                return flask.jsonify(self._installer.releases(refresh=bool(data.get("refresh"))))
            if command == "builds_list":
                return flask.jsonify({"branch": data["branch"], "builds": self._installer.builds(data["branch"])})
        except (IOError, OSError) as exc:
            flask.abort(400, description="MarlinBuilds: {}".format(exc))

        if command.startswith("accel_") and not self._settings.get_boolean(["host_accelerometer"]):
            flask.abort(400, description="Reading an accelerometer on the OctoPrint host is off")
        if command == "accel_ports":
            return flask.jsonify(self._accelerometer.ports())
        if command in ("accel_start", "accel_keep", "accel_stop"):
            try:
                if command == "accel_start":
                    self._accelerometer.start(data["port"])
                elif command == "accel_keep":
                    self._accelerometer.keep()
                else:
                    self._accelerometer.stop()
            except UserError as exc:
                flask.abort(400, description=str(exc))
            return flask.jsonify(self._accelerometer.as_dict())

        profile_id = data.get("profile")
        if profile_id not in self._printer_profile_manager.get_all():
            flask.abort(400, description="Unknown printer profile")

        if command == "set_version":
            firmware = data.get("firmware")
            version = (data.get("version") or "").strip() or None
            if firmware not in FIRMWARE_TYPES:
                flask.abort(400, description="Unknown firmware type")
            if firmware == "marlin" and version and not parse_version(version):
                flask.abort(400, description="Not a Marlin version: " + version)
            self._store.set_manual(profile_id, firmware, version, data.get("build_date"))
        elif command == "use_detected":
            self._store.use_detected(profile_id)
        elif command == "dismiss":
            self._store.dismiss(profile_id, data.get("tag"))
        else:
            try:
                if command == "builds_suggest":
                    return flask.jsonify(self._installer.suggestions(profile_id, data["branch"]))
                if command == "select_build":
                    self._installer.select(profile_id, data["branch"], data["config"], data.get("env"))
                elif command == "clear_build":
                    self._installer.clear(profile_id)
                elif command == "download":
                    self._installer.download(profile_id)
                elif command == "flash":
                    self._installer.flash(profile_id, data["method"], self._connected_profile_id())
                elif command == "shaping_read":
                    self._tuning.read(profile_id)
                elif command in ("shaping_plan", "shaping_apply"):
                    args = (profile_id, data["results"], bool(data.get("enable_ftm")), bool(data.get("save")))
                    if command == "shaping_plan":
                        return flask.jsonify(self._tuning.plan(*args))
                    self._tuning.apply(*args)
            except UserError as exc:
                flask.abort(400, description=str(exc))
            except (IOError, OSError) as exc:
                flask.abort(400, description="MarlinBuilds: {}".format(exc))

        self._push_state()
        return flask.jsonify(self._state())

    ##~~ BlueprintPlugin: the downloaded firmware file, for saving to an SD card

    @octoprint.plugin.BlueprintPlugin.route("/firmware/<profile_id>", methods=["GET"])
    def get_firmware_file(self, profile_id):
        if not Permissions.SETTINGS.can():
            flask.abort(403)
        if profile_id not in self._printer_profile_manager.get_all():
            flask.abort(404)
        path, name = self._installer.firmware_path(profile_id)
        if not path:
            flask.abort(404)
        # The file name matters: SD-card bootloaders look for a specific one
        return flask.send_file(path, as_attachment=True, download_name=name, mimetype="application/octet-stream")

    def is_blueprint_protected(self):
        return True

    def is_blueprint_csrf_protected(self):
        return True

    ##~~ Release checks

    def _check_if_due(self):
        hours = max(1, self._settings.get_int(["check_interval_hours"]) or 24)
        if self._cache.is_stale(hours * 3600):
            self._check_releases()

    def _check_releases(self, force=False):
        if not self._check_lock.acquire(False):
            return  # a check is already running
        try:
            if force:
                self._cache.data["etag"] = None  # full fetch, not a conditional one
            changed = self._cache.refresh()
            self._logger.info(
                "Checked Marlin releases: %d release(s)%s%s",
                len(self._cache.releases),
                ", changed" if changed else "",
                ", error: " + self._cache.error if self._cache.error else "",
            )
        finally:
            self._check_lock.release()
        self._push_state()

    ##~~ State for the UI

    def _current_profile_id(self):
        profile = self._printer_profile_manager.get_current_or_default()
        return profile["id"] if profile else "_default"

    def _connected_profile_id(self):
        # OctoPrint falls back to the default profile when nothing is connected, so only name a
        # profile when a printer really is connected
        return None if self._printer.is_closed_or_error() else self._current_profile_id()

    def _state(self, include_jobs=True):
        """Everything the UI shows. Jobs (with their flashing logs) only for users with SETTINGS."""
        include_pre = self._settings.get_boolean(["include_prereleases"])
        releases = parse_releases(self._cache.releases) if self._cache else []
        connected_id = self._connected_profile_id()

        printers = []
        records = self._store.all() if self._store else {}
        for pid, profile in sorted(
            self._printer_profile_manager.get_all().items(), key=lambda kv: (kv[1].get("name") or kv[0]).lower()
        ):
            rec = self._store.get(pid) if self._store else {}
            entry = dict(rec)
            entry.update(
                {
                    "id": pid,
                    "name": profile.get("name") or pid,
                    "model": profile.get("model") or "",
                    "connected": pid == connected_id,
                    "known": pid in records,
                    "methods": self._installer.methods(rec) if self._installer else [],
                }
            )
            entry.update(summarize(rec, releases, include_prereleases=include_pre))
            printers.append(entry)

        pool = [r for r in releases if include_pre or not r["prerelease"]]
        stable = [r for r in releases if not r["prerelease"]]
        return {
            "printers": printers,
            "jobs": (self._installer.jobs() if self._installer else {}) if include_jobs else None,
            "shaping": self._tuning.as_dict() if include_jobs and self._tuning else None,
            "releases": {
                "count": len(releases),
                "fetched": self._cache.fetched if self._cache else 0,
                "error": self._cache.error if self._cache else None,
                "latest": release_info(pool[0]) if pool else None,
                "tags": [r["tag"] for r in pool[:40]],  # suggestions for manual entry
                # The development head of the newest release line (bugfix-2.1.x). Offered as a
                # version choice with a warning; never as an update, since it isn't a release.
                "development": "bugfix-{}.{}.x".format(*stable[0]["version"].parts[:2]) if stable else None,
            },
        }

    def _send_message(self, data, settings_only=False):
        """Send a plugin message to the users allowed to see it: STATUS, or SETTINGS for firmware jobs."""
        try:
            permission = Permissions.SETTINGS if settings_only else Permissions.STATUS
            self._plugin_manager.send_plugin_message(self._identifier, data, permissions=[permission])
        except Exception:
            self._logger.exception("Could not send a plugin message to clients")

    def _push_state(self):
        if self._store is None:
            return
        self._send_message({"type": "state", "state": self._state(include_jobs=False)})
        if self._installer:
            self._send_message({"type": "jobs", "jobs": self._installer.jobs()}, settings_only=True)

    ##~~ Printer connect hook: keep OctoPrint off the serial port while it is being flashed

    def handle_connect(self, *args, **kwargs):
        if self._installer and self._installer.refuse_connect():
            self._logger.warning("Refused a printer connect: the printer is being flashed")
            return True  # "handled": OctoPrint doesn't connect
        return False

    ##~~ Received lines hook: replies with the input shaping settings

    def on_line_received(self, comm, line, *args, **kwargs):
        return self._tuning.on_received(comm, line) if self._tuning else line

    ##~~ Software Update hook

    def get_update_information(self):
        return {
            "marlin": {
                "displayName": "Marlin",
                "displayVersion": self._plugin_version,
                "type": "github_release",
                "user": "MarlinFirmware",
                "repo": "Marlin-OctoPrint",
                "current": self._plugin_version,
                "pip": "https://github.com/MarlinFirmware/Marlin-OctoPrint/releases/download/{target_version}/marlin.zip",
            }
        }


__plugin_name__ = "Marlin"
__plugin_pythoncompat__ = ">=3.7,<4"


def __plugin_load__():
    global __plugin_implementation__
    __plugin_implementation__ = MarlinPlugin()

    global __plugin_hooks__
    __plugin_hooks__ = {
        "octoprint.plugin.softwareupdate.check_config": __plugin_implementation__.get_update_information,
        "octoprint.printer.handle_connect": __plugin_implementation__.handle_connect,
        "octoprint.comm.protocol.gcode.received": __plugin_implementation__.on_line_received,
    }

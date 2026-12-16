# coding=utf-8
"""
Firmware for a printer: pick a MarlinBuilds build, download it, install it.

OctoPrint-side glue around builds.py (catalog, download) and flashing.py (methods, tools).
Long operations (download, flash) run in a thread, one per printer profile at a time, and report
progress to the UI with plugin messages:

  {"type": "job", "profile": id, "job": {...}}     status changes (see Job.as_dict)
  {"type": "log", "profile": id, "line": "..."}    tool output while flashing

Both go only to users with the SETTINGS permission, the ones who can download and flash.
"""

import os
import threading
import time
import warnings
from datetime import datetime, timezone

from .builds import BuildsCatalog, download_build, match_configs, release_of_branch
from .flashing import avrdude_args, find_avrdude, install_methods, is_flashable_port, run_tool

LOG_LINES = 300
RECONNECT_DELAY_SECS = 3


class UserError(Exception):
    """A request that can't be done now; the message is shown to the user."""


class Job:
    def __init__(self, kind):
        self.kind = kind  # "download" | "flash"
        self.running = True
        self.ok = None
        self.message = ""
        self.started = time.time()
        self.log = []

    def as_dict(self):
        return {
            "kind": self.kind,
            "running": self.running,
            "ok": self.ok,
            "message": self.message,
            "started": self.started,
            "log": self.log[-LOG_LINES:],
        }


class Installer:
    def __init__(self, plugin):
        self._plugin = plugin
        self._logger = plugin._logger
        folder = plugin.get_plugin_data_folder()
        self._firmware_dir = os.path.join(folder, "firmware")
        self.catalog = BuildsCatalog(os.path.join(folder, "builds"), logger=self._logger)
        self._jobs = {}
        self._lock = threading.Lock()
        self._flashing = None  # profile id while the printer's port belongs to the flashing tool

    # ~~ Helpers

    @property
    def _store(self):
        return self._plugin._store

    def _send(self, message):
        try:
            self._plugin._send_message(message, settings_only=True)
        except Exception:
            self._logger.exception("Could not send a plugin message")

    def _push_job(self, profile_id):
        job = self._jobs.get(profile_id)
        self._send({"type": "job", "profile": profile_id, "job": job.as_dict() if job else None})

    def _start_job(self, profile_id, kind, target, *args):
        with self._lock:
            current = self._jobs.get(profile_id)
            if current and current.running:
                raise UserError("Already busy: {}".format(current.kind))
            if kind == "flash" and any(j.running and j.kind == "flash" for j in self._jobs.values()):
                raise UserError("Another printer is being flashed")
            job = self._jobs[profile_id] = Job(kind)
        self._push_job(profile_id)

        def run():
            try:
                target(profile_id, job, *args)
            except UserError as exc:
                job.ok, job.message = False, str(exc)
            except Exception as exc:
                self._logger.exception("%s for profile %s failed", kind, profile_id)
                job.ok, job.message = False, "{}: {}".format(type(exc).__name__, exc)
            finally:
                job.running = False
                self._push_job(profile_id)
                self._plugin._push_state()

        threading.Thread(target=run, name="marlin-" + kind, daemon=True).start()
        return job

    def jobs(self):
        return {pid: job.as_dict() for pid, job in self._jobs.items()}

    def refuse_connect(self):
        """True while a flash owns the serial port, so OctoPrint must not connect to it."""
        profile_id = self._flashing
        if profile_id is None:
            return False
        job = self._jobs.get(profile_id)
        if job:
            job.log.append("Not connecting while flashing: OctoPrint reconnects when it's done")
            del job.log[:-LOG_LINES]
            self._push_job(profile_id)
        return True

    def _serial_connection(self):
        """(port, baudrate) of the current serial connection, or (None, None)."""
        printer = self._plugin._printer
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # deprecated in OctoPrint 2.0, still serial-only there
                _, port, baudrate, _ = printer.get_current_connection()
            return port, baudrate
        except Exception:
            return None, None

    def _find_build(self, branch, config, env):
        for b in self.catalog.builds(branch):
            if b["config"] == config and (b["env"] or None) == (env or None):
                return b
        return None

    # ~~ Catalog

    def releases(self, refresh=False):
        return self.catalog.releases(refresh=refresh)

    def builds(self, branch):
        """Compact list of a release's builds for the picker."""
        result = []
        for b in self.catalog.builds(branch):
            newest = b["files"][0] if b["files"] else {}
            result.append(
                {
                    "config": b["config"],
                    "vendor": b["vendor"],
                    "model": b["model"],
                    "variant": b["variant"],
                    "env": b["env"],
                    "file": newest.get("name"),
                    "size": newest.get("size"),
                }
            )
        return result

    def suggestions(self, profile_id, branch):
        """Builds matching what the printer reports in M115 (MACHINE_TYPE)."""
        rec = self._store.get(profile_id)
        machine = ((rec.get("detected") or {}).get("machine_type") or "").strip()
        if not machine:
            return {"machine_type": None, "configs": []}
        return {"machine_type": machine, "configs": match_configs(machine, self.catalog.builds(branch))}

    def select(self, profile_id, branch, config, env):
        build = self._find_build(branch, config, env)
        if not build:
            raise UserError("No such build in {}".format(branch))
        try:
            summary = self.catalog.config(branch, build)
        except Exception as exc:
            self._logger.warning("Could not read %s: %s", build["config_file"], exc)
            summary = None
        chosen = {
            "branch": branch,
            "release": release_of_branch(branch),
            "config": build["config"],
            "env": build["env"],
            "file": build["files"][0]["name"] if build["files"] else None,
            "config_file": build["config_file"],
            "summary": summary,
        }
        return self._store.set_build(profile_id, chosen)

    def clear(self, profile_id):
        rec = self._store.get(profile_id)
        dl = rec.get("download")
        if dl and dl.get("path"):
            try:
                os.remove(os.path.join(self._firmware_dir, dl["path"]))
            except OSError:
                pass
        return self._store.set_build(profile_id, None)

    # ~~ Download

    def download(self, profile_id):
        rec = self._store.get(profile_id)
        chosen = rec.get("build")
        if not chosen:
            raise UserError("Choose a build first")
        return self._start_job(profile_id, "download", self._download, chosen)

    def _download(self, profile_id, job, chosen):
        build = self._find_build(chosen["branch"], chosen["config"], chosen["env"])
        if not build or not build["files"]:
            raise UserError("The build is no longer in MarlinBuilds {}".format(chosen["branch"]))
        newest = build["files"][0]
        job.message = "Downloading {}".format(newest["name"])
        self._push_job(profile_id)

        dest = os.path.join(self._firmware_dir, profile_id)
        info = download_build(self.catalog.session, chosen["branch"], newest, dest)
        # Keep only this binary for the profile
        for name in os.listdir(dest):
            if name != info["name"]:
                try:
                    os.remove(os.path.join(dest, name))
                except OSError:
                    pass
        download = {
            "name": info["name"],
            "path": os.path.join(profile_id, info["name"]),
            "size": info["size"],
            "sha256": info["sha256"],
            "verified": info["verified"],
            "branch": chosen["branch"],
            "release": chosen["release"],
            "config": chosen["config"],
            "env": chosen["env"],
            "downloaded": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        self._store.set_download(profile_id, download)
        job.ok = True
        job.message = "Downloaded {} ({} bytes, checksum {})".format(
            info["name"], info["size"], {True: "verified", None: "not published"}[info["verified"]]
        )
        self._logger.info("Profile %s: %s", profile_id, job.message)

    def firmware_path(self, profile_id):
        dl = self._store.get(profile_id).get("download")
        if not dl:
            return None, None
        path = os.path.join(self._firmware_dir, dl["path"])
        return (path, dl["name"]) if os.path.isfile(path) else (None, None)

    # ~~ Install

    def methods(self, rec):
        dl = rec.get("download")
        return install_methods(dl.get("env"), dl.get("name")) if dl else []

    def flash(self, profile_id, method, connected_profile_id):
        current = self._jobs.get(profile_id)
        if current and current.running:
            raise UserError("Already busy: {}".format(current.kind))
        rec = self._store.get(profile_id)
        path, name = self.firmware_path(profile_id)
        if not path:
            raise UserError("Download the firmware first")
        if method not in self.methods(rec):
            raise UserError("'{}' can't install this firmware".format(method))
        if method != "avrdude":
            raise UserError("'{}' is installed by hand, not flashed".format(method))

        printer = self._plugin._printer
        if connected_profile_id != profile_id:
            raise UserError("Connect to this printer first: avrdude uses its serial port")
        if printer.is_printing() or printer.is_paused():
            raise UserError("The printer is busy printing")
        port, baudrate = self._serial_connection()
        if not is_flashable_port(port):
            raise UserError("The printer isn't connected through a USB serial port ({})".format(port))
        avrdude = find_avrdude(self._plugin._settings.get(["avrdude_path"]))
        if not avrdude:
            raise UserError("avrdude not found: install it (e.g. 'sudo apt install avrdude') or set its path in Settings > Marlin")

        args = avrdude_args(avrdude, rec["download"]["env"], port, path)
        return self._start_job(profile_id, "flash", self._flash, args, port, baudrate)

    def _flash(self, profile_id, job, args, port, baudrate):
        printer = self._plugin._printer

        def log(line):
            job.log.append(line)
            del job.log[:-LOG_LINES]
            self._send({"type": "log", "profile": profile_id, "line": line})

        job.message = "Disconnecting the printer"
        self._push_job(profile_id)
        self._flashing = profile_id  # from here until the reconnect, refuse other connects (see refuse_connect)
        try:
            printer.disconnect()
            time.sleep(1)

            job.message = "Flashing with avrdude"
            self._push_job(profile_id)
            log("$ " + " ".join(args))
            self._logger.info("Profile %s: %s", profile_id, " ".join(args))
            code, tail = run_tool(args, on_line=log, timeout=300)

            time.sleep(RECONNECT_DELAY_SECS)  # the board resets after flashing
        finally:
            self._flashing = None
        log("Reconnecting to {} at {}".format(port, baudrate))
        try:
            printer.connect(port=port, baudrate=baudrate, profile=profile_id)
        except Exception as exc:
            log("Reconnect failed: {}".format(exc))

        if code == 0:
            job.ok, job.message = True, "Flashed. The printer is reconnecting; its new version will show once it reports in."
        else:
            job.ok, job.message = False, "avrdude failed (exit code {}). See the log; the printer still has its old firmware unless avrdude got as far as writing.".format(code)
        self._logger.info("Profile %s: flash %s (code %s)", profile_id, "done" if code == 0 else "FAILED", code)

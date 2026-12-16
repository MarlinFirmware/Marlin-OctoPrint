# coding=utf-8
"""
Printer records: which firmware and Marlin version each OctoPrint printer profile has.

Kept in a JSON file in the plugin data folder, not in OctoPrint settings: detection writes to them
at any time, and the Settings dialog would overwrite them with its stale copy when saved.

Record per profile id (see docs/ROADMAP.md):
  firmware    "marlin" | "other" | "unknown"
  version     version text ("2.1.2.5", "bugfix-2.1.x") or None
  build_date  ISO date the firmware was built (from M115), or None
  vendor      True if a vendor-modified Marlin
  source      "manual" | "m115"  (manual entries are never overwritten by detection)
  detected    last M115 seen with this profile: firmware_name, machine_type, uuid,
              source_code_url, version, build_date, vendor, firmware, seen (ISO timestamp)
  dismissed   newest release tag the user asked not to be reminded about
  build       chosen MarlinBuilds build: branch, release, config, env, file, config summary
  download    downloaded binary: name, path, size, sha256, verified, branch, config, env, downloaded

No OctoPrint imports here, so it can be tested with plain pytest.
"""

import json
import logging
import os
import tempfile
import threading
from datetime import datetime, timezone

FIRMWARE_TYPES = ("marlin", "other", "unknown")


def _empty_record():
    return {
        "firmware": "unknown",
        "version": None,
        "build_date": None,
        "vendor": False,
        "source": None,
        "detected": None,
        "dismissed": None,
        "build": None,
        "download": None,
    }


class PrinterStore:
    def __init__(self, path, logger=None):
        self.path = path
        self._logger = logger or logging.getLogger(__name__)
        self._lock = threading.RLock()
        self._records = {}
        self._load()

    def get(self, profile_id):
        with self._lock:
            rec = _empty_record()
            rec.update(self._records.get(profile_id, {}))
            return rec

    def all(self):
        with self._lock:
            return {pid: self.get(pid) for pid in self._records}

    def record_detection(self, profile_id, parsed, firmware_data, now=None):
        """
        Store what M115 reported (parsed = versions.parse_firmware_name() result). Updates the
        record's firmware/version unless the user entered them by hand. Returns the record.
        """
        firmware_data = firmware_data or {}
        detected = dict(parsed)
        detected.update(
            {
                "firmware_name": firmware_data.get("FIRMWARE_NAME"),
                "machine_type": firmware_data.get("MACHINE_TYPE"),
                "uuid": firmware_data.get("UUID"),
                "source_code_url": firmware_data.get("SOURCE_CODE_URL"),
                "seen": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        )
        with self._lock:
            rec = self.get(profile_id)
            rec["detected"] = detected
            if rec["source"] != "manual":
                self._apply_detected(rec)
            self._records[profile_id] = rec
            self._save()
            return rec

    def set_manual(self, profile_id, firmware, version=None, build_date=None):
        if firmware not in FIRMWARE_TYPES:
            raise ValueError("firmware must be one of " + ", ".join(FIRMWARE_TYPES))
        with self._lock:
            rec = self.get(profile_id)
            rec.update(
                {
                    "firmware": firmware,
                    "version": (version or None) if firmware == "marlin" else None,
                    "build_date": (build_date or None) if firmware == "marlin" else None,
                    "vendor": False,
                    "source": "manual",
                }
            )
            self._records[profile_id] = rec
            self._save()
            return rec

    def use_detected(self, profile_id):
        """Drop a manual entry and go back to what M115 reports (or unknown if nothing was seen)."""
        with self._lock:
            rec = self.get(profile_id)
            rec.update({"firmware": "unknown", "version": None, "build_date": None, "vendor": False, "source": None})
            self._apply_detected(rec)
            self._records[profile_id] = rec
            self._save()
            return rec

    def dismiss(self, profile_id, tag):
        with self._lock:
            rec = self.get(profile_id)
            rec["dismissed"] = tag or None
            self._records[profile_id] = rec
            self._save()
            return rec

    def set_build(self, profile_id, build):
        """Choose a MarlinBuilds build (dict) or clear it (None). Clears a download of another build."""
        with self._lock:
            rec = self.get(profile_id)
            rec["build"] = build
            dl = rec.get("download")
            if dl and not (build and all(dl.get(k) == build.get(k) for k in ("branch", "config", "env"))):
                rec["download"] = None
            self._records[profile_id] = rec
            self._save()
            return rec

    def set_download(self, profile_id, download):
        with self._lock:
            rec = self.get(profile_id)
            rec["download"] = download
            self._records[profile_id] = rec
            self._save()
            return rec

    def remove(self, profile_id):
        with self._lock:
            if self._records.pop(profile_id, None) is not None:
                self._save()

    @staticmethod
    def _apply_detected(rec):
        det = rec.get("detected")
        if not det:
            return
        rec["firmware"] = det.get("firmware") or "unknown"
        rec["version"] = det.get("version")
        rec["build_date"] = det.get("build_date")
        rec["vendor"] = bool(det.get("vendor"))
        rec["source"] = "m115"

    def _load(self):
        try:
            with open(self.path) as f:
                data = json.load(f)
            if isinstance(data, dict):
                self._records = data.get("printers", {})
        except (IOError, OSError, ValueError):
            pass

    def _save(self):
        folder = os.path.dirname(self.path) or "."
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump({"version": 1, "printers": self._records}, f, indent=1)
            os.replace(tmp, self.path)
        except Exception:
            self._logger.exception("Could not save printer records to %s", self.path)
            try:
                os.remove(tmp)
            except OSError:
                pass

"""PrinterStore records and the per-printer summary (pure Python; runs with plain pytest)."""

from datetime import datetime

import pytest

from printers import PrinterStore
from versions import parse_firmware_name, parse_releases, summarize

M115_DATA = {
    "FIRMWARE_NAME": "Marlin 2.1.2.5 (Nov 19 2024 12:00:00)",
    "SOURCE_CODE_URL": "github.com/MarlinFirmware/Marlin",
    "MACHINE_TYPE": "Ender-3 V2",
    "UUID": "cede2a2f-41a2-4748-9b12-c55c62f367ff",
}
NOW = datetime(2026, 12, 6, 12, 0, 0)


@pytest.fixture
def store(tmp_path):
    return PrinterStore(str(tmp_path / "printers.json"))


def detect(store, pid, data=M115_DATA):
    return store.record_detection(pid, parse_firmware_name(data["FIRMWARE_NAME"], data), data, now=NOW)


def test_unknown_profile_is_empty(store):
    rec = store.get("nope")
    assert rec["firmware"] == "unknown" and rec["version"] is None and rec["source"] is None


def test_detection(store):
    rec = detect(store, "ender3v2")
    assert rec["firmware"] == "marlin"
    assert rec["version"] == "2.1.2.5"
    assert rec["build_date"] == "2024-11-19"
    assert rec["source"] == "m115"
    assert rec["detected"]["machine_type"] == "Ender-3 V2"
    assert rec["detected"]["seen"] == "2026-12-06T12:00:00Z"


def test_persists(store, tmp_path):
    detect(store, "ender3v2")
    store.dismiss("ender3v2", "2.1.3")
    again = PrinterStore(str(tmp_path / "printers.json"))
    assert again.get("ender3v2")["version"] == "2.1.2.5"
    assert again.get("ender3v2")["dismissed"] == "2.1.3"


def test_manual_wins_over_detection(store):
    store.set_manual("p", "marlin", "2.1.3")
    rec = detect(store, "p")
    assert rec["version"] == "2.1.3"
    assert rec["source"] == "manual"
    assert rec["detected"]["version"] == "2.1.2.5"  # still recorded for display


def test_use_detected(store):
    store.set_manual("p", "marlin", "2.1.3")
    detect(store, "p")
    rec = store.use_detected("p")
    assert rec["version"] == "2.1.2.5" and rec["source"] == "m115"


def test_use_detected_without_detection(store):
    store.set_manual("p", "marlin", "2.1.3")
    rec = store.use_detected("p")
    assert rec["firmware"] == "unknown" and rec["version"] is None and rec["source"] is None


def test_manual_other_firmware_clears_version(store):
    rec = store.set_manual("p", "other", "2.1.3")
    assert rec["firmware"] == "other" and rec["version"] is None


def test_manual_bad_firmware_type(store):
    with pytest.raises(ValueError):
        store.set_manual("p", "smoothie")


def test_detect_not_marlin(store):
    data = {"FIRMWARE_NAME": "Klipper"}
    rec = store.record_detection("k", parse_firmware_name("Klipper", data), data)
    assert rec["firmware"] == "other" and rec["version"] is None


def test_remove(store):
    detect(store, "p")
    store.remove("p")
    store.remove("never-existed")
    assert store.all() == {}


def test_build_and_firmware(store):
    build = {"branch": "release-2.1.3", "config": "Sovol/SV-03", "env": "mega2560"}
    store.set_build("p", build)
    store.set_download("p", dict(build, name="firmware.hex"))
    assert store.get("p")["download"]["name"] == "firmware.hex"
    assert store.get("p")["firmware"] == "unknown"  # the firmware type is a different field
    store.set_build("p", dict(build))  # same build again: download kept
    assert store.get("p")["download"] is not None
    store.set_build("p", dict(build, env="mega1280"))  # another build: stale download dropped
    assert store.get("p")["download"] is None and store.get("p")["build"]["env"] == "mega1280"


# ~~ summarize


def test_summary_alerts(github_releases):
    releases = parse_releases(github_releases)
    rec = {"firmware": "marlin", "version": "2.1.2.5", "dismissed": None}
    s = summarize(rec, releases)
    assert s["same_line"]["tag"] == "2.1.2.10"
    assert s["newest"]["tag"] == "2.1.3"
    assert s["alert"] is True and s["alert_tag"] == "2.1.3"
    assert set(s["newest"]) == {"tag", "name", "url", "published", "prerelease"}


@pytest.mark.parametrize("dismissed, alert", [("2.1.3", False), ("2.1.2.10", True), ("2.2.0", False), ("junk", True)])
def test_summary_dismissed(github_releases, dismissed, alert):
    rec = {"firmware": "marlin", "version": "2.1.2.5", "dismissed": dismissed}
    assert summarize(rec, parse_releases(github_releases))["alert"] is alert


def test_summary_up_to_date(github_releases):
    s = summarize({"firmware": "marlin", "version": "2.1.3"}, parse_releases(github_releases))
    assert s == {"same_line": None, "newest": None, "alert": False, "alert_tag": None}


@pytest.mark.parametrize("rec", [{"firmware": "other"}, {"firmware": "unknown"}, {"firmware": "marlin", "version": None}])
def test_summary_nothing_to_say(github_releases, rec):
    assert summarize(rec, parse_releases(github_releases))["alert"] is False

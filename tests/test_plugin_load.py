"""
Smoke test: the plugin module loads and registers its implementation and hooks.

Needs OctoPrint importable, so it runs in the dev container (`task test`) and is skipped elsewhere.
"""

import pytest

pytest.importorskip("octoprint")

import octoprint_marlin  # noqa: E402


def test_plugin_load():
    octoprint_marlin.__plugin_load__()
    impl = octoprint_marlin.__plugin_implementation__
    assert isinstance(impl, octoprint_marlin.MarlinPlugin)
    assert "octoprint.plugin.softwareupdate.check_config" in octoprint_marlin.__plugin_hooks__


def test_settings_defaults():
    defaults = octoprint_marlin.MarlinPlugin().get_settings_defaults()
    assert defaults == {
        "check_interval_hours": 24,
        "include_prereleases": False,
        "avrdude_path": "",
        "resonance_tester_url": "https://dbuezas.github.io/usb-Input-shaper-calibrator/",
        "host_accelerometer": False,
        "accelerometer_port": "",
    }


def test_api_commands():
    commands = octoprint_marlin.MarlinPlugin().get_api_commands()
    assert set(commands) == {
        "set_version", "use_detected", "dismiss", "check_now",
        "builds_releases", "builds_list", "builds_suggest", "select_build", "clear_build", "download", "flash",
        "shaping_read", "shaping_plan", "shaping_apply",
        "accel_ports", "accel_start", "accel_keep", "accel_stop",
    }

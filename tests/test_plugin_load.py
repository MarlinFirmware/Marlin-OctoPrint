"""
Smoke test: the plugin module loads and registers its implementation and hooks.

Needs OctoPrint importable, so run it in the dev container: `task test`.
"""

import octoprint_marlin


def test_plugin_load():
    octoprint_marlin.__plugin_load__()
    impl = octoprint_marlin.__plugin_implementation__
    assert isinstance(impl, octoprint_marlin.MarlinPlugin)
    assert "octoprint.comm.protocol.firmware.info" in octoprint_marlin.__plugin_hooks__


def test_settings_defaults():
    defaults = octoprint_marlin.MarlinPlugin().get_settings_defaults()
    assert defaults["printers"] == {}

# coding=utf-8
"""
OctoPrint-Marlin

Tracks which Marlin version each printer (OctoPrint printer profile) runs and tells the user
when a newer Marlin release is available for it. See docs/ROADMAP.md for the plan.

This is the project skeleton: it registers the plugin, its settings and UI assets, and logs the
firmware info OctoPrint reads from M115 so the detection path can be developed against it.
"""

import octoprint.plugin


class MarlinPlugin(
    octoprint.plugin.StartupPlugin,
    octoprint.plugin.SettingsPlugin,
    octoprint.plugin.AssetPlugin,
    octoprint.plugin.TemplatePlugin,
):
    ##~~ StartupPlugin

    def on_after_startup(self):
        self._logger.info("Marlin plugin %s loaded", self._plugin_version)

    ##~~ SettingsPlugin

    def get_settings_defaults(self):
        # Schema planned in docs/ROADMAP.md ("Settings"). Bump get_settings_version() and add
        # on_settings_migrate() whenever a stored key changes shape.
        return {
            "printers": {},  # printer profile id -> per-printer record
            "check_interval_hours": 24,
            "include_prereleases": False,
        }

    def get_settings_version(self):
        return 1

    ##~~ AssetPlugin

    def get_assets(self):
        return {
            "js": ["js/marlin.js"],
            "css": ["css/marlin.css"],
            "less": ["less/marlin.less"],
        }

    ##~~ TemplatePlugin

    def get_template_configs(self):
        return [{"type": "settings", "custom_bindings": True}]

    def is_template_autoescaped(self):
        return True

    ##~~ octoprint.comm.protocol.firmware.info hook

    def on_firmware_info(self, comm_instance, firmware_name, firmware_data, *args, **kwargs):
        # Called after OctoPrint parses the M115 reply. firmware_data is the parsed key/value
        # dict (FIRMWARE_NAME, SOURCE_CODE_URL, MACHINE_TYPE, UUID, ...).
        profile = self._printer_profile_manager.get_current_or_default()
        self._logger.info(
            "Firmware info for profile %r: name=%r data=%r",
            profile.get("id"),
            firmware_name,
            firmware_data,
        )

    ##~~ Software Update hook

    def get_update_information(self):
        return {
            "marlin": {
                "displayName": "Marlin",
                "displayVersion": self._plugin_version,
                "type": "github_release",
                "user": "MarlinFirmware",
                "repo": "OctoPrint-Marlin",
                "current": self._plugin_version,
                "pip": "https://github.com/MarlinFirmware/OctoPrint-Marlin/archive/{target_version}.zip",
            }
        }


__plugin_name__ = "Marlin"
__plugin_pythoncompat__ = ">=3.7,<4"


def __plugin_load__():
    global __plugin_implementation__
    __plugin_implementation__ = MarlinPlugin()

    global __plugin_hooks__
    __plugin_hooks__ = {
        "octoprint.comm.protocol.firmware.info": __plugin_implementation__.on_firmware_info,
        "octoprint.plugin.softwareupdate.check_config": __plugin_implementation__.get_update_information,
    }

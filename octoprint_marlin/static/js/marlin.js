/*
 * View model for OctoPrint-Marlin
 *
 * Author: Scott Lahteine
 * License: GPL-3.0-or-later
 */
$(function () {
    function MarlinViewModel(parameters) {
        var self = this;

        self.settingsViewModel = parameters[0];
    }

    OCTOPRINT_VIEWMODELS.push({
        construct: MarlinViewModel,
        dependencies: ["settingsViewModel"],
        elements: ["#settings_plugin_marlin"]
    });
});

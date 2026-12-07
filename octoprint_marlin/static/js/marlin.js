/*
 * View model for OctoPrint-Marlin
 *
 * Settings > Marlin: the Marlin version of each printer profile and the releases newer than it.
 * Also shows a notification for each printer with a newer release the user hasn't dismissed.
 *
 * Author: Scott Lahteine
 * License: GPL-3.0-or-later
 */
$(function () {
    function MarlinViewModel(parameters) {
        var self = this;

        self.settingsViewModel = parameters[0];
        self.loginState = parameters[1];
        self.access = parameters[2];

        self.printers = ko.observableArray([]);
        self.latest = ko.observable();
        self.tags = ko.observableArray([]);
        self.development = ko.observable(); // "bugfix-2.1.x", the development head
        self.fetched = ko.observable(0);
        self.fetchError = ko.observable();
        self.checking = ko.observable(false);
        self.pluginSettings = ko.observable();

        self._notified = {}; // "<profile>:<version>:<tag>" -> PNotify, so each alert shows once per page load

        self.canEdit = ko.pureComputed(function () {
            return self.loginState.hasPermission(self.access.permissions.SETTINGS);
        });

        self.fetchedText = ko.pureComputed(function () {
            return self.fetched()
                ? _.sprintf(gettext("checked %(ago)s"), { ago: formatTimeAgo(self.fetched()) })
                : "";
        });

        // ~~ Display helpers

        self.isDevVersion = function (version) {
            return /^(bugfix-)?\d+\.\d+\.x\b/i.test(version || "");
        };

        // Version suggestions for manual entry: the development head first, then releases
        self.versionChoices = ko.pureComputed(function () {
            var choices = _.map(self.tags(), function (tag) {
                return { value: tag, label: "" };
            });
            if (self.development()) {
                choices.unshift({
                    value: self.development(),
                    label: gettext("development branch, not a release")
                });
            }
            return choices;
        });

        self._today = function () {
            var d = new Date();
            var pad = function (n) {
                return ("0" + n).slice(-2);
            };
            return [d.getFullYear(), pad(d.getMonth() + 1), pad(d.getDate())].join("-");
        };

        // "built 2026-11-01, 35 days ago (today is 2026-12-06)" for a development build
        self.buildAgeText = function (p) {
            if (!self.isDevVersion(p.version)) return "";
            var today = self._today();
            if (!p.build_date) {
                return _.sprintf(gettext("build date unknown (today is %(today)s)"), { today: today });
            }
            var days = Math.round((Date.parse(today) - Date.parse(p.build_date)) / 86400000);
            return _.sprintf(gettext("built %(date)s, %(days)s day(s) ago (today is %(today)s)"), {
                date: p.build_date,
                days: days,
                today: today
            });
        };

        self.firmwareText = function (p) {
            if (p.firmware === "marlin") {
                return p.version ? "Marlin " + p.version : gettext("Marlin, version unknown");
            }
            if (p.firmware === "other") {
                return gettext("Not Marlin");
            }
            return gettext("Unknown");
        };

        self.sourceText = function (p) {
            var parts = [];
            if (p.source === "m115" && p.detected) {
                parts.push(
                    _.sprintf(gettext("reported by the printer %(ago)s"), {
                        ago: formatTimeAgo(Date.parse(p.detected.seen) / 1000)
                    })
                );
            } else if (p.source === "manual") {
                parts.push(gettext("entered by hand"));
            } else {
                parts.push(gettext("not connected yet"));
            }
            if (p.build_date && !self.isDevVersion(p.version)) {
                parts.push(_.sprintf(gettext("built %(date)s"), { date: p.build_date }));
            }
            return parts.join(", ");
        };

        // ~~ State from the backend

        self.applyState = function (state) {
            self.latest(state.releases.latest);
            self.tags(state.releases.tags);
            self.development(state.releases.development);
            self.fetched(state.releases.fetched);
            self.fetchError(state.releases.error);

            var editing = {};
            _.each(self.printers(), function (p) {
                if (p.editing()) editing[p.id] = p;
            });

            self.printers(
                _.map(state.printers, function (p) {
                    var old = editing[p.id];
                    p.editing = ko.observable(!!old);
                    p.editFirmware = ko.observable(old ? old.editFirmware() : p.firmware);
                    p.editVersion = ko.observable(old ? old.editVersion() : p.version || "");
                    p.editBuildDate = ko.observable(old ? old.editBuildDate() : p.build_date || "");
                    p.editError = ko.observable(old ? old.editError() : "");
                    return p;
                })
            );

            self.notify(state.printers);
        };

        self.requestState = function () {
            if (!self.loginState.hasPermission(self.access.permissions.STATUS)) return;
            OctoPrint.simpleApiGet("marlin").done(self.applyState);
        };

        self.command = function (command, data) {
            return OctoPrint.simpleApiCommand("marlin", command, data || {})
                .done(self.applyState)
                .fail(function (xhr) {
                    new PNotify({
                        title: gettext("Marlin"),
                        text: self._errorText(xhr),
                        type: "error"
                    });
                });
        };

        self._errorText = function (xhr) {
            // OctoPrint 2.x answers abort(400, description=...) with {"error": ...}, 1.x with an HTML page
            if (xhr && xhr.responseJSON && xhr.responseJSON.error) return xhr.responseJSON.error;
            var m = /<p>(.*?)<\/p>/.exec((xhr && xhr.responseText) || "");
            return m ? $("<div>").html(m[1]).text() : gettext("The request failed.");
        };

        // ~~ Actions

        self.checkNow = function () {
            self.checking(true);
            self.command("check_now").always(function () {
                self.checking(false);
            });
        };

        self.startEdit = function (p) {
            p.editFirmware(p.firmware === "unknown" ? "marlin" : p.firmware);
            p.editVersion(p.version || "");
            p.editBuildDate(p.build_date || "");
            p.editError("");
            p.editing(true);
        };

        self.cancelEdit = function (p) {
            p.editing(false);
        };

        self.saveEdit = function (p) {
            var data = { profile: p.id, firmware: p.editFirmware() };
            if (data.firmware === "marlin") {
                data.version = (p.editVersion() || "").trim();
                if (self.isDevVersion(data.version)) data.build_date = p.editBuildDate() || null;
            }
            OctoPrint.simpleApiCommand("marlin", "set_version", data)
                .done(function (state) {
                    // The pushed state may already have replaced the row objects (keeping them
                    // in edit mode), so end editing on the current row for this printer, not on p
                    self.applyState(state);
                    _.each(self.printers(), function (q) {
                        if (q.id === p.id) q.editing(false);
                    });
                })
                .fail(function (xhr) {
                    p.editError(self._errorText(xhr));
                });
        };

        self.useDetected = function (p) {
            self.command("use_detected", { profile: p.id });
        };

        self.dismiss = function (p) {
            self.command("dismiss", { profile: p.id, tag: p.alert_tag });
        };

        self.undismiss = function (p) {
            self.command("dismiss", { profile: p.id, tag: null });
        };

        // ~~ Notifications

        self.notify = function (printers) {
            var wanted = {};
            _.each(printers, function (p) {
                if (!p.alert) return;
                // Keyed by version too, so a changed version replaces a notice with stale text
                var key = [p.id, p.version, p.alert_tag].join(":");
                wanted[key] = true;
                if (self._notified[key]) return;
                self._notified[key] = self._showAlert(p);
            });
            // Close notifications that no longer apply (dismissed, updated, version changed)
            _.each(_.keys(self._notified), function (key) {
                if (!wanted[key]) {
                    if (self._notified[key]) self._notified[key].remove();
                    delete self._notified[key];
                }
            });
        };

        self._showAlert = function (p) {
            var lines = [];
            if (p.same_line) {
                lines.push(
                    _.sprintf(gettext("%(tag)s is available in the same release line."), {
                        tag: _.escape(p.same_line.tag)
                    })
                );
            }
            if (p.newest) {
                lines.push(
                    _.sprintf(gettext("%(tag)s is the newest Marlin release."), {
                        tag: _.escape(p.newest.tag)
                    })
                );
            }
            var text =
                "<p>" +
                _.sprintf(gettext("%(printer)s has %(firmware)s."), {
                    printer: "<strong>" + _.escape(p.name) + "</strong>",
                    firmware: _.escape(self.firmwareText(p))
                }) +
                (self.isDevVersion(p.version) ? "<br><small>" + _.escape(self.buildAgeText(p)) + "</small>" : "") +
                "</p><p>" +
                lines.join("<br>") +
                "</p>";

            var options = {
                title: gettext("Marlin update available"),
                text: text,
                type: "info",
                hide: false
            };
            var buttons = [
                {
                    text: gettext("Details"),
                    click: function (notice) {
                        notice.remove();
                        self.settingsViewModel.show("#settings_plugin_marlin");
                    }
                }
            ];
            if (self.canEdit()) {
                buttons.push({
                    text: gettext("Don't remind me"),
                    click: function (notice) {
                        notice.remove();
                        self.dismiss(p);
                    }
                });
            }
            options.confirm = { confirm: true, buttons: buttons };
            options.buttons = { closer: true, sticker: false };
            return new PNotify(options);
        };

        // ~~ OctoPrint callbacks

        self.onBeforeBinding = function () {
            self.pluginSettings(self.settingsViewModel.settings.plugins.marlin);
        };

        self.onStartupComplete = self.requestState;
        self.onUserLoggedIn = self.requestState;
        self.onSettingsShown = self.requestState;

        self.onUserLoggedOut = function () {
            self.printers([]);
            self.notify([]);
        };

        self.onDataUpdaterPluginMessage = function (plugin, data) {
            if (plugin !== "marlin" || !data || data.type !== "state") return;
            if (!self.loginState.hasPermission(self.access.permissions.STATUS)) return;
            self.applyState(data.state);
        };
    }

    OCTOPRINT_VIEWMODELS.push({
        construct: MarlinViewModel,
        dependencies: ["settingsViewModel", "loginStateViewModel", "accessViewModel"],
        elements: ["#settings_plugin_marlin"]
    });
});

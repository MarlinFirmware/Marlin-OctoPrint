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

            if (state.jobs) self.jobs(state.jobs); // only sent to users with SETTINGS
            if (state.shaping) self.shaping(state.shaping);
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
                        title_escape: true,
                        text: self._errorText(xhr),
                        text_escape: true,
                        type: "error"
                    });
                });
        };

        self._errorText = function (xhr) {
            // OctoPrint 2.x answers abort(400, description=...) with {"error": ...}, 1.x with an HTML page
            if (xhr && xhr.responseJSON && xhr.responseJSON.error) return xhr.responseJSON.error;
            var m = /<p>(.*?)<\/p>/.exec((xhr && xhr.responseText) || "");
            // DOMParser decodes the entities without running scripts or loading images
            return m ? new DOMParser().parseFromString(m[1], "text/html").body.textContent : gettext("The request failed.");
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

            // The text is HTML: every value in it is escaped above with _.escape
            var options = {
                title: gettext("Marlin update available"),
                title_escape: true,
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


        // ~~ Firmware tab: pick a MarlinBuilds build, download it, install it

        self.txt = {
            unnamed: gettext("(not named)"),
            download: gettext("Download"),
            downloadAgain: gettext("Download again"),
            verified: gettext("checksum verified"),
            noChecksum: gettext("no checksum published"),
            match: gettext("match"),
            possibleMatch: gettext("possible match"),
            noMatch: gettext("No build matches the name this printer reports. Pick one below."),
            noName: gettext("Connect the printer to get suggestions, or pick a build below."),
            choose: gettext("Choose..."),
            noAccel: gettext("(none)")
        };

        self.jobs = ko.observable({}); // profile id -> job (see installer.py)
        self.selectedId = ko.observable();
        self.selected = ko.pureComputed(function () {
            var id = self.selectedId();
            return _.find(self.printers(), function (p) {
                return p.id === id;
            });
        });

        // Follow the connected printer (else the first one) until the user picks one
        self._userPicked = false;
        self.printers.subscribe(function (printers) {
            if (!printers.length || (self._userPicked && self.selected())) return;
            var connected = _.find(printers, function (p) {
                return p.connected;
            });
            var want = connected || self.selected() || printers[0];
            if (want.id !== self.selectedId()) self.selectedId(want.id);
        });
        self.pickPrinter = ko.pureComputed({
            read: self.selectedId,
            write: function (id) {
                // Knockout writes here too when it renders the options; only a change from an
                // already chosen printer to another one is the user's pick
                if (self.selectedId() !== undefined && id !== self.selectedId()) self._userPicked = true;
                self.selectedId(id);
            }
        });

        self.fwReleases = ko.observableArray([]);
        self.fwBranch = ko.observable();
        self.fwBuilds = ko.observableArray([]);
        self.fwLoading = ko.observable(false);
        self.fwError = ko.observable();
        self.fwSuggest = ko.observable({ machine_type: null, configs: [] });
        self.fwVendor = ko.observable();
        self.fwConfig = ko.observable();
        self.fwEnv = ko.observable();
        self._buildsCache = {};

        self.fwReleaseChoices = ko.pureComputed(function () {
            var pre = self.pluginSettings() && ko.unwrap(self.pluginSettings().include_prereleases);
            return _.filter(self.fwReleases(), function (r) {
                return pre || r.release.indexOf("-") < 0;
            });
        });

        self.fwVendors = ko.pureComputed(function () {
            return _.uniq(_.map(self.fwBuilds(), "vendor")).sort(function (a, b) {
                return a.toLowerCase().localeCompare(b.toLowerCase());
            });
        });

        self.fwConfigs = ko.pureComputed(function () {
            var vendor = self.fwVendor();
            var seen = {};
            var configs = [];
            _.each(self.fwBuilds(), function (b) {
                if (b.vendor !== vendor || seen[b.config]) return;
                seen[b.config] = true;
                configs.push({ config: b.config, label: b.model + (b.variant ? " / " + b.variant : "") });
            });
            return configs;
        });

        self.fwEnvs = ko.pureComputed(function () {
            var config = self.fwConfig();
            return _.map(
                _.filter(self.fwBuilds(), function (b) {
                    return b.config === config;
                }),
                function (b) {
                    return { key: b.env || "", label: (b.env || self.txt.unnamed) + "  (" + b.file + ")" };
                }
            );
        });

        // Choose the only env automatically
        self.fwEnvs.subscribe(function (envs) {
            self.fwEnv(envs.length === 1 ? envs[0].key : undefined);
        });

        // A build can be used once a config and its env are chosen. Builds without an env folder
        // (2.1.2.5 and older) have the env key "", so test for a choice, not a truthy value.
        self.fwReady = ko.pureComputed(function () {
            var env = self.fwEnv();
            return !!self.fwConfig() && env !== undefined && env !== null;
        });

        self.loadReleases = function () {
            if (!self.canEdit()) return;
            self.fwLoading(true);
            OctoPrint.simpleApiCommand("marlin", "builds_releases", {})
                .done(function (r) {
                    self.fwReleases(r.releases);
                    self.fwError(r.error && !r.releases.length ? r.error : null);
                    if (!self.fwBranch() && self.fwReleaseChoices().length) {
                        self.fwBranch(self.fwReleaseChoices()[0].branch);
                    }
                })
                .fail(function (xhr) {
                    self.fwError(self._errorText(xhr));
                })
                .always(function () {
                    self.fwLoading(false);
                });
        };

        self.fwBranch.subscribe(function (branch) {
            self.fwVendor(undefined);
            self.fwBuilds([]);
            if (!branch) return;
            if (self._buildsCache[branch]) {
                self.fwBuilds(self._buildsCache[branch]);
                self.loadSuggestions();
                return;
            }
            self.fwLoading(true);
            OctoPrint.simpleApiCommand("marlin", "builds_list", { branch: branch })
                .done(function (r) {
                    self._buildsCache[r.branch] = r.builds;
                    if (self.fwBranch() === r.branch) {
                        self.fwBuilds(r.builds);
                        self.fwError(null);
                        self.loadSuggestions();
                    }
                })
                .fail(function (xhr) {
                    self.fwError(self._errorText(xhr));
                })
                .always(function () {
                    self.fwLoading(false);
                });
        });

        self.loadSuggestions = function () {
            // Read the id, not self.selected(): this runs from a selectedId subscription, before
            // the selected computed has caught up
            var id = self.selectedId();
            var branch = self.fwBranch();
            self.fwSuggest({ machine_type: null, configs: [] });
            if (!id || !branch || !self.canEdit()) return;
            OctoPrint.simpleApiCommand("marlin", "builds_suggest", { profile: id, branch: branch }).done(function (r) {
                // Ignore a late answer for a printer or release that is no longer selected
                if (self.selectedId() === id && self.fwBranch() === branch) self.fwSuggest(r);
            });
        };
        self.selectedId.subscribe(function () {
            self.loadSuggestions();
        });

        self.pickConfig = function (suggestion) {
            var build = _.find(self.fwBuilds(), function (b) {
                return b.config === suggestion.config;
            });
            if (!build) return;
            self.fwVendor(build.vendor);
            self.fwConfig(build.config);
        };

        self.selectBuild = function () {
            var p = self.selected();
            if (!p || !self.fwConfig()) return;
            self.command("select_build", {
                profile: p.id,
                branch: self.fwBranch(),
                config: self.fwConfig(),
                env: self.fwEnv() || null
            });
        };

        self.clearBuild = function (p) {
            self.command("clear_build", { profile: p.id });
        };

        self.download = function (p) {
            self.command("download", { profile: p.id });
        };

        self.flashAvrdude = function (p) {
            showConfirmationDialog({
                title: gettext("Flash the printer?"),
                message: _.sprintf(
                    gettext(
                        "OctoPrint will disconnect from %(printer)s and write %(file)s to its board with avrdude. Don't unplug or power off the printer until it's done. Flashing from OctoPrint is experimental."
                    ),
                    { printer: _.escape(p.name), file: _.escape(p.download.name) }
                ),
                proceed: gettext("Flash"),
                onproceed: function () {
                    self.command("flash", { profile: p.id, method: "avrdude" });
                }
            });
        };

        self.busy = function (p) {
            var job = self.jobs()[p.id];
            return !!(job && job.running);
        };

        self.jobFor = function (p) {
            return self.jobs()[p.id] || null;
        };

        self.firmwareUrl = function (p) {
            return BASEURL + "plugin/marlin/firmware/" + encodeURIComponent(p.id);
        };

        self.nameMismatch = function (p) {
            var reported = p.detected && p.detected.machine_type;
            var built = p.build && p.build.summary && p.build.summary.machine_name;
            return !!(reported && built && reported.toLowerCase() !== built.toLowerCase());
        };

        self.formatSize = function (bytes) {
            return bytes ? formatSize(bytes) : "";
        };

        self._onJobMessage = function (data) {
            var jobs = _.clone(self.jobs());
            if (data.type === "job") {
                jobs[data.profile] = data.job;
            } else if (data.type === "log" && jobs[data.profile]) {
                var job = _.clone(jobs[data.profile]);
                job.log = (job.log || []).concat([data.line]).slice(-300);
                jobs[data.profile] = job;
            }
            self.jobs(jobs);
        };

        // ~~ Input shaping: the Resonance Tester runs in its own window and sends the shapers here

        self.shaping = ko.observable({ reading: false, report: null, shapers: null, error: null });
        self.shaperResults = ko.observable(); // {x: {type, fHz, zeta, vtol}, ...} from the tester
        self.shaperPlan = ko.observable(); // what the backend makes of them, see shaping.py plan()
        self.shaperPlanError = ko.observable();
        self.shaperEnableFtm = ko.observable(false);
        self.shaperSave = ko.observable(false);
        self._tester = null;

        var SHAPER_NAMES = ["none", "ZV", "ZVD", "ZVDD", "ZVDDD", "EI", "2HEI", "3HEI", "MZV"]; // M493 C

        // Only the settings of the printer that is shown
        self.shapingReport = ko.pureComputed(function () {
            var s = self.shaping();
            return s.report && s.profile === self.selectedId() ? s.report : null;
        });

        self.shapingSummary = ko.pureComputed(function () {
            var r = self.shapingReport();
            if (!r) return "";
            if (!r.ftm && _.isEmpty(r.standard)) {
                return gettext("This firmware has no input shaping. Build it with FT_MOTION or INPUT_SHAPING_X / INPUT_SHAPING_Y.");
            }
            if (!r.ftm) return gettext("This firmware has input shaping for standard motion only (ZV).");
            var lines = [r.ftm.active ? gettext("Fixed-Time Motion is on.") : gettext("Fixed-Time Motion is off.")];
            lines.push(
                r.ftm.shapers
                    ? _.sprintf(gettext("Its shapers: %(list)s."), {
                          list: _.map(r.ftm.shapers, function (c) {
                              return SHAPER_NAMES[c] || c;
                          }).join(", ")
                      })
                    : gettext("This Marlin version doesn't report which shapers it was built with.")
            );
            return lines.join(" ");
        });

        self.shapingRows = ko.pureComputed(function () {
            var r = self.shapingReport();
            if (!r) return [];
            var ftmAxes = (r.ftm && r.ftm.axes) || {};
            return _.map(
                _.filter(["x", "y", "z"], function (a) {
                    return ftmAxes[a] || r.standard[a];
                }),
                function (a) {
                    var f = ftmAxes[a];
                    var s = r.standard[a];
                    var values = function (v) {
                        return _.sprintf(gettext("%(freq)s Hz, damping %(zeta)s"), { freq: v.freq, zeta: v.zeta });
                    };
                    return {
                        axis: a.toUpperCase(),
                        ftm: !f ? "-" : f.code ? (SHAPER_NAMES[f.code] || f.code) + ", " + values(f) : gettext("none"),
                        standard: !s ? "-" : s.freq ? "ZV, " + values(s) : gettext("none")
                    };
                }
            );
        });

        self._testerUrl = function () {
            return ko.unwrap(self.pluginSettings().resonance_tester_url);
        };

        // ~~ Accelerometer on the OctoPrint host: the backend reads it, this passes the data to the tester

        self.accel = ko.observable({ port: null, running: false, error: null });
        self.accelPorts = ko.observableArray([]);
        self.accelPort = ko.observable();
        self._accelWanted = false; // this page's tester asked for the data
        self._accelMessages = 0;

        // A hidden setting, until the public tester can use this
        self.hostAccel = ko.pureComputed(function () {
            var settings = self.pluginSettings();
            return !!settings && !!ko.unwrap(settings.host_accelerometer);
        });

        self.loadAccelPorts = function () {
            if (!self.canEdit() || !self.hostAccel()) return;
            OctoPrint.simpleApiCommand("marlin", "accel_ports", {}).done(function (r) {
                // Don't guess from the USB ID: many printers have the same one as the accelerometer boards
                var want = self.accelPort() || r.chosen;
                self.accelPorts(r.ports);
                self.accelPort(_.any(r.ports, { port: want }) ? want : undefined);
            });
        };

        self._toTester = function (message) {
            if (self._tester && !self._tester.closed) {
                self._tester.postMessage(message, new URL(self._testerUrl()).origin);
            }
        };

        self._sendAccelState = function (state) {
            self._toTester({ type: "resonance-tester:accel-state", running: state.running, error: state.error });
        };

        self._startAccel = function () {
            self._accelWanted = true;
            OctoPrint.simpleApiCommand("marlin", "accel_start", { port: self.accelPort() }).fail(function (xhr) {
                self._accelWanted = false;
                self._sendAccelState({ running: false, error: self._errorText(xhr) });
            });
        };

        self._stopAccel = function () {
            if (!self._accelWanted) return;
            self._accelWanted = false;
            OctoPrint.simpleApiCommand("marlin", "accel_stop", {});
        };

        self._onAccelState = function (state) {
            self.accel(state);
            if (self._accelWanted) self._sendAccelState(state);
            if (!state.running) self._accelWanted = false;
        };

        self._onAccelData = function (base64) {
            if (!self._accelWanted) return;
            if (!self._tester || self._tester.closed) {
                self._stopAccel();
                return;
            }
            var text = atob(base64);
            var data = new Uint8Array(text.length);
            for (var i = 0; i < text.length; i++) data[i] = text.charCodeAt(i);
            self._toTester({ type: "resonance-tester:accel-data", data: data });
            // Counted, not timed: browsers slow down the timers of a page in the background
            if (++self._accelMessages % 100 === 0) OctoPrint.simpleApiCommand("marlin", "accel_keep", {});
        };

        // Tell the tester which shapers and sample rate this firmware has, and if there's an accelerometer here
        self._sendHostInfo = function () {
            if (!self._tester || self._tester.closed) return;
            var s = self.shaping();
            var info = { type: "resonance-tester:host", name: "OctoPrint", accelerometer: self.hostAccel() && !!self.accelPort() };
            if (self.shapingReport()) {
                if (s.shapers) info.shapers = s.shapers;
                if (s.report.ftm && s.report.ftm.fs) info.ftmFs = s.report.ftm.fs;
            }
            self._tester.postMessage(info, new URL(self._testerUrl()).origin);
        };

        self.openTester = function (p) {
            // Not "noopener": the tester answers through window.opener
            self._tester = window.open(self._testerUrl(), "marlin_resonance_tester");
            if (!self.shapingReport() && !self.shaping().reading) self.readShaping(p);
        };

        self.readShaping = function (p) {
            self.command("shaping_read", { profile: p.id });
        };

        window.addEventListener("message", function (e) {
            if (!self._tester || e.source !== self._tester || !e.data) return;
            if (e.origin !== new URL(self._testerUrl()).origin) return;
            if (e.data.type === "resonance-tester:ready") {
                self._stopAccel(); // left over if the tester was reloaded
                self._sendHostInfo();
            } else if (e.data.type === "resonance-tester:accel-start") {
                self._startAccel();
            } else if (e.data.type === "resonance-tester:accel-stop") {
                self._stopAccel();
            } else if (e.data.type === "resonance-tester:results") {
                self.shaperEnableFtm(false);
                self.shaperSave(false);
                self.shaperResults(e.data.results);
            }
        });

        self._shaperArgs = function () {
            return {
                profile: self.selectedId(),
                results: self.shaperResults(),
                enable_ftm: self.shaperEnableFtm(),
                save: self.shaperSave()
            };
        };

        // The backend checks the shapers and makes the G-code; ask again when anything changes
        self._planRequest = 0;
        self.updateShaperPlan = function () {
            var request = ++self._planRequest;
            if (!self.shaperResults()) {
                self.shaperPlan(null);
                self.shaperPlanError(null);
                return;
            }
            OctoPrint.simpleApiCommand("marlin", "shaping_plan", self._shaperArgs())
                .done(function (plan) {
                    if (request !== self._planRequest) return;
                    self.shaperPlan(plan);
                    self.shaperPlanError(null);
                })
                .fail(function (xhr) {
                    if (request !== self._planRequest) return;
                    self.shaperPlan(null);
                    self.shaperPlanError(self._errorText(xhr));
                });
        };
        _.each(
            [self.shaperResults, self.shaperEnableFtm, self.shaperSave, self.shapingReport],
            function (observable) {
                observable.subscribe(self.updateShaperPlan);
            }
        );
        self.shapingReport.subscribe(self._sendHostInfo);
        self.accelPort.subscribe(self._sendHostInfo);

        self.shaperProblems = ko.pureComputed(function () {
            var plan = self.shaperPlan();
            var results = self.shaperResults();
            if (!plan || !results) return [];
            var texts = {
                shaper: gettext("%(axis)s: this firmware was built without the %(type)s shaper."),
                axis: gettext("%(axis)s: this firmware has no input shaping for this axis."),
                zv_only: gettext("%(axis)s: this firmware only has the ZV shaper, not %(type)s.")
            };
            return _.map(plan.problems, function (p) {
                return _.sprintf(texts[p.reason], {
                    axis: p.axis.toUpperCase(),
                    type: String((results[p.axis] || {}).type).toUpperCase()
                });
            });
        });

        self.canApplyShapers = ko.pureComputed(function () {
            var plan = self.shaperPlan();
            var p = self.selected();
            return !!(self.canEdit() && p && p.connected && plan && plan.commands.length && !self.shaping().reading);
        });

        self.applyShapers = function () {
            self.command("shaping_apply", self._shaperArgs()).done(function () {
                self.shaperResults(null);
            });
        };

        self.discardShapers = function () {
            self.shaperResults(null);
        };

        self.onTabChange = function (current) {
            if (current === "#marlin" && !self.fwReleases().length) self.loadReleases();
            if (current === "#marlin" && !self.accelPorts().length) self.loadAccelPorts();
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
            if (plugin !== "marlin" || !data) return;
            if (!self.loginState.hasPermission(self.access.permissions.STATUS)) return;
            if (data.type === "state") self.applyState(data.state);
            else if (data.type === "jobs") self.jobs(data.jobs || {});
            else if (data.type === "shaping") self.shaping(data.shaping);
            else if (data.type === "accel") self._onAccelState(data.accel);
            else if (data.type === "accel_data") self._onAccelData(data.data);
            else if (data.type === "job" || data.type === "log") self._onJobMessage(data);
        };
    }

    OCTOPRINT_VIEWMODELS.push({
        construct: MarlinViewModel,
        dependencies: ["settingsViewModel", "loginStateViewModel", "accessViewModel"],
        elements: ["#settings_plugin_marlin", "#marlin"]
    });
});

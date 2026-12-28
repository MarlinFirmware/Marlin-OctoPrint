# AGENTS.md

Guidance for coding agents working on OctoPrint-Marlin, an OctoPrint plugin (identifier `marlin`,
package `octoprint_marlin`) for printers running Marlin firmware.

## Read first

- `docs/ROADMAP.md`: what the plugin will do, phase by phase, and the settings schema. Keep it current
  when a design decision changes.
- `dev/compose.yml`: the development OctoPrint and its test printers.

## Layout

    octoprint_marlin/__init__.py     plugin class: events, API, timer, state pushed to the UI
    octoprint_marlin/versions.py     version parsing, M115 interpretation, update selection (pure)
    octoprint_marlin/releases.py     GitHub release list with ETag cache (pure)
    octoprint_marlin/printers.py     per-printer records in the data folder (pure)
    octoprint_marlin/builds.py       MarlinBuilds catalog, config parsing, matching, download (pure)
    octoprint_marlin/flashing.py     install methods, avrdude command, tool runner (pure)
    octoprint_marlin/installer.py    OctoPrint glue: pick/download/flash jobs (needs OctoPrint)
    octoprint_marlin/shaping.py      input shaping: M493/M503 replies, result checks, G-code (pure)
    octoprint_marlin/accelerometer.py  reads a USB accelerometer on the OctoPrint host (pure)
    octoprint_marlin/tuning.py       OctoPrint glue: input shapers, accelerometer (needs OctoPrint)
    octoprint_marlin/templates/      Jinja2 templates (autoescaped; use |safe only where needed)
    octoprint_marlin/static/         js/ css/ less/ assets
    tests/                           pytest; conftest.py imports the pure modules top-level
    tests/fixtures/                  recorded GitHub releases, MarlinBuilds trees, config files
    dev/                             Docker dev environment (compose file, entrypoint, dev settings,
                                     fake_marlin.py and fake_avrdude.py test devices)
    extras/marlin.md                 plugins.octoprint.org listing stub (fill in before publishing)

## Dev loop

All commands run from the repo root; `task` may be `uvx --from go-task-bin task`.

1. `task dev:up` starts OctoPrint on http://localhost:5050 (compose project `mh-octo`, volume
   `mh-octo_octoprint`). The repo is mounted at `/plugin-src` and installed editable on first start.
2. Python changes: `task dev:restart`. Metadata/entry-point changes in `pyproject.toml`:
   `task dev:reinstall`. JS/templates: reload the browser (bundling and caching are off).
3. `task test` runs pytest in the container (all tests). Plain `pytest` on the host runs the pure
   modules' tests and skips the OctoPrint one. Keep versions/releases/printers free of OctoPrint
   imports (and of imports between each other's package paths) so this keeps working.
   installer.py and __init__.py need OctoPrint and are covered by the container run and live checks.
4. Check behaviour through OctoPrint's REST API with the API key from the container's
   `/octoprint/octoprint/config.yaml` (`api.key`), e.g. `POST /api/connection` with
   `{"command":"connect","port":"VIRTUAL"}`, then read `/octoprint/octoprint/logs/octoprint.log`.
   The virtual printer's M115 reports `VIRTUAL_FIRMWARE` from `dev/.env`.
5. Real Marlin: run MarlinSimUI with `--serial-port 8199` and connect to
   `socket://host.docker.internal:8199`. The simulator's socket takes one client at a time.
6. Serial-port features (flashing): `docker exec -d mh-octo-octoprint-1 python
   /plugin-src/dev/fake_marlin.py` makes a Marlin-like printer on `/tmp/ttyFAKEMARLIN` (add it to
   `serial.additionalPorts`), and `avrdude_path: /plugin-src/dev/fake_avrdude.py` "flashes" it: the
   fake printer then reports the new version in M115. `touch /tmp/fake_avrdude_fail` makes it fail.
   Stop the fake printer by PID afterwards and undo the two settings.
7. Resonance Tester: serve a local build (`pnpm build && pnpm exec vite preview`) and set
   `plugins.marlin.resonance_tester_url` to it. Its **Simulate** button replaces the accelerometer.
   The accelerometer on the host is hidden for now: set `plugins.marlin.host_accelerometer` to `true`.
   Then start MarlinSimUI with `--accel-port 8203` and set `plugins.marlin.accelerometer_port` to `socket://host.docker.internal:8203`: it follows the simulated
   printer, so an `M495` sweep finds its resonance (55 Hz on X, 42 Hz on Y).
   Open OctoPrint by its LAN address too: localhost counts as secure and hides Web Serial problems.
8. OctoPrint 1.11 (still supported): run a throwaway second instance on its own volume,
   `OCTOPRINT_PORT=5051 OCTOPRINT_IMAGE=octoprint/octoprint:latest docker compose -p mh-octo111
   -f dev/compose.yml up -d` (`latest` is 1.11.8), and remove it with `down -v` afterwards.

## Conventions

- Python code stays compatible with the `requires-python` floor in `pyproject.toml` (3.7 for now).
- Never block OctoPrint's comm thread in a hook: hooks record data and return; network and file work
  goes to a background thread or `octoprint.util.RepeatedTimer`.
- Network calls (GitHub API) are rate-limited and cached; the plugin must work offline.
- Settings changes: bump `get_settings_version()` and migrate in `on_settings_migrate()`.
- User-visible strings go through `gettext` (`_()` in templates, `gettext()` in JS).
- Support OctoPrint 1.11 and 2.x. Prefer events (e.g. `FirmwareData`) over serial-only comm hooks,
  which 2.x moved into the `serial_connector` plugin. Error replies are JSON `{"error": ...}` in both.
  To reconnect, `printer.connect(port=, baudrate=, profile=)` works in both; `get_current_connection()`
  is deprecated in 2.x but still returns the serial port and baud.
- Long operations (downloads, flashing) run as per-profile jobs in `installer.py` and report with
  `{"type": "job"}` / `{"type": "log"}` plugin messages; never in the request thread.
- Printer record field names are shared across features: check `printers.py` before adding one
  (`firmware` is the firmware type; the downloaded binary is `download`).
- Commits: one logical change each, title prefixed with a gitmoji Unicode character
  (e.g. `✨ Detect Marlin version from M115`), no trailing period, body usually empty.
- Verify in the dev OctoPrint before calling a change done; say what was and wasn't tested.

## Frontend pitfalls

- OctoPrint's `_` is lodash **3.10** plus `_.sprintf`: no lodash 4 functions (`_.uniqBy`, ...) and
  no underscore.string helpers (`_.lpad`, `_.unescapeHTML`). A throwing helper inside a Knockout
  binding or computed silently breaks the rest of the view (a whole row, or an unfinished request).
- Knockout fires `change` itself when it renders a select's options, and a subscription on an
  observable can run before computeds that depend on it update: read the observable, not the
  computed, inside such subscriptions; detect user picks with a writable computed.
- Don't put Jinja-translated strings inside `data-bind` JavaScript literals (an apostrophe in a
  translation breaks them); use `gettext()` strings from the view model instead.
- The backend pushes new state (`plugin_message`) before the API response arrives, so row objects
  may already be replaced when a `.done()` runs: act on the current row by id, not the captured one.
- PNotify notices are `position: fixed` (`offsetParent` is null); test visibility with
  `getComputedStyle(el).display`.
- Logging in a test browser: the API key can't open a UI session. Use a temporary user with
  `accessControl.autologinLocal` on the dev instance, and remove both afterwards.
- Reload the page after JS changes with a real reload: navigating to the same URL with a new
  `#hash` keeps the old scripts.

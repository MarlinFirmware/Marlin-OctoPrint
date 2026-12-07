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
    octoprint_marlin/templates/      Jinja2 templates (autoescaped; use |safe only where needed)
    octoprint_marlin/static/         js/ css/ less/ assets
    tests/                           pytest; conftest.py imports the pure modules top-level
    tests/fixtures/releases.json     recorded GitHub releases (refresh with `gh api --paginate`)
    dev/                             Docker dev environment (compose file, entrypoint, dev settings)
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
4. Check behaviour through OctoPrint's REST API with the API key from the container's
   `/octoprint/octoprint/config.yaml` (`api.key`), e.g. `POST /api/connection` with
   `{"command":"connect","port":"VIRTUAL"}`, then read `/octoprint/octoprint/logs/octoprint.log`.
   The virtual printer's M115 reports `VIRTUAL_FIRMWARE` from `dev/.env`.
5. Real Marlin: run MarlinSimUI with `--serial-port 8199` and connect to
   `socket://host.docker.internal:8199`. The simulator's socket takes one client at a time.

## Conventions

- Python code stays compatible with the `requires-python` floor in `pyproject.toml` (3.7 for now).
- Never block OctoPrint's comm thread in a hook: hooks record data and return; network and file work
  goes to a background thread or `octoprint.util.RepeatedTimer`.
- Network calls (GitHub API) are rate-limited and cached; the plugin must work offline.
- Settings changes: bump `get_settings_version()` and migrate in `on_settings_migrate()`.
- User-visible strings go through `gettext` (`_()` in templates, `gettext()` in JS).
- Support OctoPrint 1.11 and 2.x. Prefer events (e.g. `FirmwareData`) over serial-only comm hooks,
  which 2.x moved into the `serial_connector` plugin. Error replies are JSON `{"error": ...}` in both.

## Frontend pitfalls

- OctoPrint's `_` is lodash plus `_.sprintf`; underscore.string helpers such as `_.lpad` and
  `_.unescapeHTML` do NOT exist. A throwing helper inside a Knockout binding silently breaks the
  rest of the row (every `visible:` element shows at once).
- The backend pushes new state (`plugin_message`) before the API response arrives, so row objects
  may already be replaced when a `.done()` runs: act on the current row by id, not the captured one.
- PNotify notices are `position: fixed` (`offsetParent` is null); test visibility with
  `getComputedStyle(el).display`.
- Logging in a test browser: the API key can't open a UI session. Use a temporary user with
  `accessControl.autologinLocal` on the dev instance, and remove both afterwards.
- Commits: one logical change each, title prefixed with a gitmoji Unicode character
  (e.g. `✨ Detect Marlin version from M115`), no trailing period, body usually empty.
- Verify in the dev OctoPrint before calling a change done; say what was and wasn't tested.

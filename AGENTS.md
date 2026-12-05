# AGENTS.md

Guidance for coding agents working on OctoPrint-Marlin, an OctoPrint plugin (identifier `marlin`,
package `octoprint_marlin`) for printers running Marlin firmware.

## Read first

- `docs/ROADMAP.md`: what the plugin will do, phase by phase, and the settings schema. Keep it current
  when a design decision changes.
- `dev/compose.yml`: the development OctoPrint and its test printers.

## Layout

    octoprint_marlin/__init__.py     plugin class, hooks, __plugin_load__
    octoprint_marlin/templates/      Jinja2 templates (autoescaped; use |safe only where needed)
    octoprint_marlin/static/         js/ css/ less/ assets
    tests/                           pytest
    dev/                             Docker dev environment (compose file, entrypoint, dev settings)
    extras/marlin.md                 plugins.octoprint.org listing stub (fill in before publishing)

## Dev loop

All commands run from the repo root; `task` may be `uvx --from go-task-bin task`.

1. `task dev:up` starts OctoPrint on http://localhost:5050 (compose project `mh-octo`, volume
   `mh-octo_octoprint`). The repo is mounted at `/plugin-src` and installed editable on first start.
2. Python changes: `task dev:restart`. Metadata/entry-point changes in `pyproject.toml`:
   `task dev:reinstall`. JS/templates: reload the browser (bundling and caching are off).
3. `task test` runs pytest in the container (tests import OctoPrint). Pure-logic modules should stay
   importable without OctoPrint so their tests also run with plain `pytest` on the host.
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
- Commits: one logical change each, title prefixed with a gitmoji Unicode character
  (e.g. `✨ Detect Marlin version from M115`), no trailing period, body usually empty.
- Verify in the dev OctoPrint before calling a change done; say what was and wasn't tested.

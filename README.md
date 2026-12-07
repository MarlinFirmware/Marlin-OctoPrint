# OctoPrint-Marlin

An [OctoPrint](https://octoprint.org) plugin for printers running [Marlin](https://marlinfw.org).

It records which Marlin version each of your printers (printer profiles) runs, read automatically
from the printer when OctoPrint connects or entered by hand, and notifies you when a newer Marlin
release is available for it: the newest in the printer's own release line and the newest overall.
Development (`bugfix-2.1.x`) builds are tracked by build date. Later releases will help manage
configurations and build and install firmware. See [docs/ROADMAP.md](docs/ROADMAP.md).

**Status:** in development. Works on OctoPrint 1.11 and 2.0; not yet published.

Settings > Marlin lists your printers and the updates for each; the release check interval and
whether to include prereleases are set there too.

## Setup

Install via the bundled [Plugin Manager](https://docs.octoprint.org/en/main/bundledplugins/pluginmanager.html)
or manually using this URL:

    https://github.com/MarlinFirmware/OctoPrint-Marlin/archive/main.zip

## Development

Requires Docker. Tasks use [Task](https://taskfile.dev); without it installed, prefix each with
`uvx --from go-task-bin`.

    task dev:up        # OctoPrint at http://localhost:5050 with this plugin installed (editable)
    task dev:restart   # after Python changes (JS and templates reload with the browser)
    task dev:logs      # plugin lines of octoprint.log
    task test          # pytest inside the container
    task dev:down

`dev/compose.yml` explains the settings (`dev/.env`) and the two test printers: OctoPrint's
virtual printer (port `VIRTUAL`, answers M115 as Marlin) and the Marlin simulator.

## License

GPL-3.0-or-later

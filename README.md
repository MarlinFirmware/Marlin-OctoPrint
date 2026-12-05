# OctoPrint-Marlin

An [OctoPrint](https://octoprint.org) plugin for printers running [Marlin](https://marlinfw.org).

Planned first release: record which Marlin version each of your printers runs (read automatically
from the printer, or entered by hand) and get notified when a newer Marlin release is available for
it. Later releases will help manage configurations and build and install firmware.
See [docs/ROADMAP.md](docs/ROADMAP.md).

**Status:** in early development, not yet ready for use.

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

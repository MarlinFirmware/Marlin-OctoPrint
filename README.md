# OctoPrint-Marlin

An [OctoPrint](https://octoprint.org) plugin for printers running [Marlin](https://marlinfw.org).

It records which Marlin version each of your printers (printer profiles) runs, read automatically
from the printer when OctoPrint connects or entered by hand, and notifies you when a newer Marlin
release is available for it: the newest in the printer's own release line and the newest overall.
Development (`bugfix-2.1.x`) builds are tracked by build date.

The **Marlin** tab gets firmware for a printer from
[MarlinBuilds](https://github.com/MarlinFirmware/MarlinBuilds), the Marlin project's prebuilt
firmware for its example configurations: it suggests builds matching the name the printer reports,
downloads the one you pick (checksum verified), and installs it: flashed over USB with avrdude
for AVR boards, or saved with the exact file name to copy to the SD card for boards that update
from SD. More install methods and building from source with PlatformIO are next.

It also sets input shapers: it opens the
[Marlin USB Resonance Tester](https://github.com/dbuezas/usb-Input-shaper-calibrator), which measures
resonance with a USB accelerometer plugged into your computer (in Chrome, Edge or Opera), and sends
the shapers you pick to the printer after you check the G-code.

Later releases will help manage configurations. See [docs/ROADMAP.md](docs/ROADMAP.md).

**Requirements:** OctoPrint 1.11 or newer. Tested on 1.11.8 and 2.0.2.

**Status:** early release. Flashing AVR boards over USB with avrdude has been tested on a real
printer, but on few boards so far, so it is still marked experimental.

Settings > Marlin lists your printers and the updates for each; the release check interval,
whether to include prereleases, the avrdude path, and the address of the Resonance Tester are set
there too.

Flashing AVR boards needs avrdude on the OctoPrint host (`sudo apt install avrdude` on OctoPi).

## Setup

Install via the bundled [Plugin Manager](https://docs.octoprint.org/en/main/bundledplugins/pluginmanager.html)
or manually using this URL:

    https://github.com/MarlinFirmware/Marlin-OctoPrint/releases/latest/download/marlin.zip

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

# OctoPrint-Marlin roadmap

Status: phase 1 implemented (version per printer, release alerts), tested on OctoPrint 2.0.2 and
1.11.8 in Docker with the virtual printer. Not yet tried with a real USB printer or the simulator.

## Phase 1: Marlin version per printer, new-release alerts (done)

Code: `octoprint_marlin/versions.py` (parsing, update selection), `releases.py` (GitHub list +
cache), `printers.py` (per-printer records), `__init__.py` (OctoPrint wiring),
`templates/marlin_settings.jinja2` + `static/js/marlin.js` (Settings > Marlin, notifications).

### "Printer"

OctoPrint manages one connection at a time; each physical printer is a **printer profile**
(Settings > Printer Profiles). The plugin keeps one record per profile id and credits what M115
reports to the profile selected for that connection. Records of deleted profiles are dropped on
`PrinterProfileDeleted`. A profile is shown as "connected" only while a printer is connected
(OctoPrint falls back to the default profile when nothing is).

### Storage

Settings (`plugins.marlin` in config.yaml) hold only the options:

```yaml
plugins:
  marlin:
    _config_version: 1
    check_interval_hours: 24          # 1..720, coerced to int on save
    include_prereleases: false        # offer betas such as 2.1.3-b3
```

Per-printer records are **not** settings: they live in `<data folder>/marlin/printers.json`,
because detection writes them at any time and the Settings dialog would overwrite them with its
stale copy on Save. Record per profile id:

```yaml
firmware: marlin | other | unknown
version: "2.1.2.5"            # entered by hand, or the last detected value
build_date: "2024-11-19"      # from M115's (__DATE__ __TIME__), or entered for development builds
vendor: false                 # vendor-modified Marlin (extra version text / non-Marlin SOURCE_CODE_URL)
source: manual | m115         # manual entries are never overwritten by detection
detected:                     # last M115 seen on this profile (for display / diagnosis)
  firmware_name, machine_type, uuid, source_code_url, version, build_date, vendor, firmware, seen
dismissed: "2.1.3"            # no reminders until a release newer than this
```

The release list is cached in `<data folder>/marlin/releases.json` with its ETag.

### Detecting the version

- The `FirmwareData` event (`{"name", "data"}`), fired by OctoPrint 1.x and 2.x after it parses the
  M115 reply. Used instead of the `octoprint.comm.protocol.firmware.info` hook, which in 2.x
  belongs to the serial connector only.
- M115 is `FIRMWARE_NAME:Marlin <DETAILED_BUILD_VERSION> (<__DATE__> <__TIME__>)` plus
  `SOURCE_CODE_URL`, `MACHINE_TYPE`, `UUID`, ... (Marlin `src/gcode/host/M115.cpp`).
- Firmware is Marlin when `FIRMWARE_NAME` starts with `Marlin`. Version strings handled:
  - releases `2.1.2.5`, `2.1.3`, `2.1` (= 2.1.0), hotfix `1.0.2-1`; prereleases `2.1.3-b3`,
    `1.1.0-RC8` (GitHub does NOT mark the 2.1.3 betas as prerelease, so the tag text decides);
  - development builds `bugfix-2.1.x` / `bugfix-2.0.x` (see below);
  - vendor builds that add their own text or report a vendor `SOURCE_CODE_URL`: the base version is
    tracked and the printer is marked "vendor build" (a newer upstream release may need a new
    configuration for that machine);
  - anything else: firmware "marlin" with no version; the user picks one.
- Manual entry always wins over detection (`source: manual`); "Use detected" goes back.
- Later: match a printer to its profile by M115 `UUID` when the user connects with the wrong profile.

### Release data

- GitHub Releases of `MarlinFirmware/Marlin` (up to 3 pages of 100), conditional requests with
  `If-None-Match` (a 304 doesn't count against the unauthenticated limit of 60 requests/hour per IP).
- A timer every 15 minutes fetches when the cache is older than `check_interval_hours`; "Check now"
  forces a full fetch. Never per page load.
- Offline / rate-limited: the cached list stays, the error is shown on the settings page.
- Ordering is by version, not by date: maintenance releases of older lines come out after newer
  lines (2.1.1.9 was published after 2.1.3).

### "A newer release for this machine"

Marlin maintains several release lines at once (2.0.9.x, 2.1.0.x, 2.1.1.x, 2.1.2.x, 2.1.3, ...). For
a printer on release V the plugin offers:

1. **Same line**: the newest release with the same first three parts (2.1.2.5 -> 2.1.2.10).
   Lowest risk: same configuration format.
2. **Newest**: the newest release overall (2.1.3) if newer and not already (1). Usually needs a
   configuration migration, which is what phase 2 is for.

Prereleases only when `include_prereleases` is on; a final release always beats its betas.

### Development builds (bugfix-M.m.x)

`bugfix-2.1.x` is the development head, so it is almost always newer than any release:

- A printer on `bugfix-M.m.x` is offered only the newest release of the M.m line, and only if it
  was published after the printer's build date (older lines' maintenance releases never count),
  plus the newest release of a newer line (bugfix-2.0.x -> 2.1.3) whatever the dates. Without a
  build date nothing is offered.
- Its build date, the age in days and today's date are shown with the printer and in the alert,
  since the branch changes daily and the age is what tells how current the build is.
- It is never offered as an update. The development head of the newest line (`bugfix-2.1.x`) is
  offered as a choice for manual entry, labeled and warned as "development branch, not a release";
  choosing it asks for the build date.

### Alerts

- A PNotify message per printer whose newest offered release isn't dismissed, when the UI loads and
  whenever the state changes (pushed via `plugin_message`). Buttons: Details (opens Settings > Marlin)
  and, with the SETTINGS permission, "Don't remind me" (stores `dismissed`).
- Settings > Marlin lists every printer profile: firmware, version, source, detected M115, build
  date/age for development builds, available updates, and Edit / Use detected / Don't remind me /
  Remind me again.
- API (`/api/plugin/marlin`): GET state (STATUS permission); commands `set_version`,
  `use_detected`, `dismiss`, `check_now` (SETTINGS permission).
- Optional later: navbar badge; OctoPrint's Announcements plugin feed.

### Testing

- Host, no OctoPrint needed: `pytest` (versions, releases, printers; recorded GitHub release JSON
  in `tests/fixtures/releases.json`, no network).
- Dev OctoPrint (`task test`, plus manual checks): the virtual printer answers M115 with
  `VIRTUAL_FIRMWARE` (or `plugins.virtual_printer.firmwareName`, read at each connect).
- Still to do: MarlinSimUI (`socket://host.docker.internal:8199`) for a real Marlin M115, a real
  USB printer, OctoPi on a Raspberry Pi.

## Phase 2: configuration management

- Get the printer's configuration: user upload of `Configuration.h`/`Configuration_adv.h`/
  `config.ini`, or from the firmware where it embeds it (`CONFIGURATION_EMBEDDING`).
- Migrate a configuration to the target release with Marlin's migration tooling (shared with
  MarlinWebBuild, oldest supported source version 2.0.0).
- Offer the matching example configuration from MarlinFirmware/Configurations for the machine.

## Phase 3: build and install

- Build with PlatformIO on the OctoPrint host (Raspberry Pi: check toolchain availability and disk/
  RAM for each target platform), or fetch a build from MarlinWebBuild (no login needed to download).
- Install: SD-card copy or flashing. Earlier decision: rely on OctoPrint-FirmwareUpdater
  (avrdude, bossac, stm32flash, SD copy) rather than writing a flasher.
- Prior art to read first: OctoPrint-FirmwareUpdater, Marlin Flasher (`marlin_flasher`).

## Open questions

- Minimum OctoPrint / Python: currently `>=3.7` (OctoPi 0.18). Raise to 3.9 if that is too limiting.
- Should "newest stable" be suggested for vendor builds at all, or only same-line updates?
- Publish under plugins.octoprint.org once phase 1 works (`extras/marlin.md` is the listing stub).

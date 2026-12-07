# OctoPrint-Marlin roadmap

Status: phase 1 done (version per printer, release alerts). Phase 2 in progress: MarlinBuilds
downloads, avrdude flashing and SD-card install done; more install methods and PlatformIO builds next.
Tested on OctoPrint 2.0.2 (and phase 1 on 1.11.8) in Docker; not yet with real hardware.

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

## Phase 2: firmware: MarlinBuilds, flashing, building (in progress)

The plugin takes over what OctoPrint-Marlin-Flasher (Renaud11232, MIT) does, and adds prebuilt
firmware from MarlinBuilds. Decisions (2026-12-06), replacing the earlier plan to rely on
OctoPrint-FirmwareUpdater for installs:

- Flashing is done by this plugin, in stages: avrdude for AVR boards over the printer's USB, then
  SD-card boards, then stm32flash / DFU / USB-drive boards.
- Building from source uses PlatformIO only (Marlin 2.x builds with it for every board);
  Marlin-Flasher's arduino-cli path is dropped.
- Order: MarlinBuilds browser + matching + download, avrdude, SD-card install, PlatformIO build.

Code: `builds.py` (catalog, config parsing, matching, download), `flashing.py` (methods, avrdude
command, tool runner), `installer.py` (OctoPrint glue, jobs), the **Marlin** tab
(`templates/marlin_tab.jinja2`), `GET /plugin/marlin/firmware/<profile>` (the downloaded file).

### MarlinBuilds (done)

- One branch per release (`release-2.1.3`, ... back to `release-2.1.2.5`). Layout:
  `builds/<Vendor>/<Model>[/<Variant>...]/` holds the config file (`Config.h`, `config.ini` in
  2.1.2.10 and older, `marlin_config.json` in one 2.1.3 config), with one folder per PlatformIO env
  below it holding `<name>.zip` + `<stem>.bin|hex.sha256.txt`. 2.1.2.5 has no env folders.
- No index file: one `git/trees/<head sha>?recursive=1` API request per release (about 3,700
  entries for 2.1.3, not truncated), cached per branch head; the branch list is re-read every 6 h.
  Files come from raw.githubusercontent.com (not rate-limited like the API).
- Each zip holds one binary whose name the bootloader needs (`firmware.bin`, `Robin_nano35.bin`,
  `firmware-<date>.bin` for boards that want a new name each time); the name is kept. The
  published SHA-256 is of that binary (checked: it is not of the zip) and is verified on download.
- Repeated full rebuilds left several dated zips in 80 of 2.1.3's env folders; the newest is used.
- Matching: M115 `MACHINE_TYPE` (= `CUSTOM_MACHINE_NAME`) against vendor/model folder names; an
  exact match is labeled "match", others "possible match" (e.g. "CR-10 SE", which has no build,
  scores 85 against CR-10S). The chosen build shows its own `CUSTOM_MACHINE_NAME` and
  `MOTHERBOARD`, with a warning when the name differs from what the printer reports.
- The user picks the env (chip): several are offered when a board shipped with different chips
  (STM32F103RC / RE). M115 doesn't report the board or chip, so this can't be automatic.

### Install methods

- **avrdude (done)**: AVR envs with a `.hex` (`AVR_ENVS` in `flashing.py`: mcu, programmer and baud
  from Marlin `ini/avr.ini` and platform-atmelavr board files). Same flags as PlatformIO
  (`-D`, verify on). Disconnects the printer, flashes, waits 3 s, reconnects with the same port,
  baud and profile; M115 then records the new version by itself. Requires the printer connected
  through a real serial port (not VIRTUAL or socket://), not printing; one flash at a time.
  avrdude comes from PATH or Settings > Marlin (`avrdude_path`); not bundled.
- **SD card (done: manual copy)**: the browser saves the binary under its exact name, with steps.
- Next: Marlin binary file transfer to the printer's SD card when M115 reports
  `Cap:BINARY_FILE_TRANSFER:1` (few example configs enable it); stm32flash, DFU (dfu-util), and
  USB-drive boards (`*_usb_flash_drive*` envs, LPC176x); `at90usb1286_*` (Teensy/DFU) AVR envs.
- Gap: flashing needs a connection with the printer's profile. A board with broken firmware may
  never connect, so add "flash on port ..." for a disconnected printer.

### PlatformIO build (next)

- Install PlatformIO Core into a venv in the plugin data folder (like Marlin-Flasher), build a
  Marlin source tree for the chosen env, then install with the methods above (`pio run -t upload`
  for boards PlatformIO can upload to). Raspberry Pi: check toolchain availability, disk and RAM.
- Source: a Marlin release + the matching MarlinFirmware/Configurations config, or an uploaded
  project zip (Marlin-Flasher parity). Builds take long on a Pi; MarlinWebBuild is the faster
  route for custom configs (download needs no login).

### Testing

- Host pytest: `builds.py` (recorded trees of 2.1.3 / 2.1.2.10 / 2.1.2.5 trimmed to a few vendors,
  one config file of each kind), `flashing.py` (with a fake tool script).
- Dev OctoPrint: `dev/fake_marlin.py` (a Marlin-like printer on a pty, `/tmp/ttyFAKEMARLIN`) and
  `dev/fake_avrdude.py` (set as `avrdude_path`; "flashes" a new version the fake printer then
  reports). Tested: real 2.1.3 downloads (AVR and STM32, checksums verified), the flash flow
  end to end, failure and refusal paths, the UI flow.
- Not tested: a real board (avrdude against a real bootloader), OctoPi.

## Phase 3: configuration management

- Get the printer's configuration: user upload of `Configuration.h`/`Configuration_adv.h`/
  `config.ini`, or from the firmware where it embeds it (`CONFIGURATION_EMBEDDING`).
- Migrate a configuration to the target release with Marlin's migration tooling (shared with
  MarlinWebBuild, oldest supported source version 2.0.0).
- Build it (phase 2) and install it.

## Open questions

- Minimum OctoPrint / Python: currently `>=3.7` (OctoPi 0.18). Raise to 3.9 if that is too limiting.
- Should "newest stable" be suggested for vendor builds at all, or only same-line updates?
- Publish under plugins.octoprint.org once phase 1 works (`extras/marlin.md` is the listing stub).
- Bundle avrdude (e.g. PlatformIO's tool-avrdude package) or keep asking users to install it?

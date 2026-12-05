# OctoPrint-Marlin roadmap

Status: project skeleton only. The plugin loads, has its settings defaults, and logs the firmware
info OctoPrint reads from M115. Nothing below is implemented yet.

## Phase 1: Marlin version per printer, new-release alerts

### "Printer"

OctoPrint manages one connection at a time; each physical printer is a **printer profile**
(Settings > Printer Profiles). The plugin keeps one record per profile id and attaches whatever is
detected on a connection to the profile that is current at that moment
(`_printer_profile_manager.get_current_or_default()`). Records of deleted profiles are dropped on
`PrinterProfileDeleted`.

### Settings

```yaml
plugins:
  marlin:
    _config_version: 1
    check_interval_hours: 24
    include_prereleases: false        # offer betas such as 2.1.3-b3
    printers:
      <profile id>:
        firmware: marlin | other | unknown
        version: "2.1.2.5"            # what the user entered, or the last detected value
        source: manual | m115         # manual entries are never overwritten by detection
        detected:                     # last M115 seen on this profile (for display / diagnosis)
          firmware_name: "Marlin 2.1.2.5 (Nov 19 2024 12:00:00)"
          machine_type: "Ender-3 V2"
          uuid: "..."
          source_code_url: "github.com/MarlinFirmware/Marlin"
          seen: <iso timestamp>
        dismissed: "2.1.3"            # newest release the user said "don't tell me again" about
```

### Detecting the version

- Hook `octoprint.comm.protocol.firmware.info` (already wired) receives OctoPrint's parsed M115:
  `FIRMWARE_NAME:Marlin <DETAILED_BUILD_VERSION> (<__DATE__> <__TIME__>)` plus `SOURCE_CODE_URL`,
  `MACHINE_TYPE`, `UUID`, ... (Marlin `src/gcode/host/M115.cpp`).
- Firmware is Marlin when `FIRMWARE_NAME` starts with `Marlin`. Version strings to handle:
  - releases `2.1.2.5`, `2.1.3`, prereleases `2.1.3-b3` (note: GitHub does NOT mark the 2.1.3 betas
    as prerelease, so classify by the tag text);
  - development builds `bugfix-2.1.x` / `bugfix-2.0.x`: not comparable by number. Say "development
    build of the 2.1.x line" and use the build date from the parenthesized `__DATE__` to tell whether
    a release came out after it;
  - vendor builds (Creality, Anycubic, ...) that report a Marlin base version plus their own text,
    or a vendor `SOURCE_CODE_URL`: track the base version, but mark it "vendor build" since a newer
    upstream release may not support that machine without a new config.
  - anything unparseable: keep the raw string, ask the user to pick the version.
- Manual entry always wins over detection (`source: manual`), with a "use detected" button.
- Later: match a printer to its profile by M115 `UUID` when the user connects with the wrong profile.

### Release data

- GitHub Releases of `MarlinFirmware/Marlin` (`GET /repos/MarlinFirmware/Marlin/releases`), with
  `If-None-Match`/ETag, cached in the plugin data folder. Unauthenticated limit is 60 requests/hour
  per IP, so: check at startup, then every `check_interval_hours`; never per page load.
- Work offline: keep the last cached list and say when it was fetched.

### "A newer release for this machine"

Marlin maintains several release lines at once (2.0.9.x, 2.1.0.x, 2.1.1.x, 2.1.2.x, 2.1.3, ...). For
a printer on version V show two things:

1. **Update in the same line**: the newest release with the same first three parts
   (2.1.2.5 -> 2.1.2.10). Lowest risk: same configuration format.
2. **Newest stable release** (e.g. 2.1.3), if newer than (1): needs a configuration migration, which
   is what phase 2 is for.

Prereleases only when `include_prereleases` is on. Link each to its GitHub release page/notes.

### Alerts

- After a check (and when the UI loads), a PNotify message per printer with an update, from the
  plugin's view model via `plugin_message`. "Don't tell me again for this version" stores `dismissed`.
- A Settings > Marlin page listing every printer profile: firmware, version, source, detected M115,
  available updates, and the manual-entry controls.
- Optional later: navbar badge; OctoPrint's Announcements plugin feed.

### Testing

- Unit tests (pure Python) for version parsing/classification and the "newer for this machine"
  logic, using recorded release JSON fixtures, no network.
- Integration in the dev OctoPrint (`dev/compose.yml`): the virtual printer answers M115 with
  `VIRTUAL_FIRMWARE`, so each version format above can be tried by changing one env var.
- MarlinSimUI (`socket://host.docker.internal:8199`) for a real Marlin M115.
- OctoPrint `canary` image (2.x) before each release (`OCTOPRINT_IMAGE` in `dev/.env`).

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

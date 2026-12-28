# OctoPrint-Marlin roadmap

Status: released as 0.1.2 (OctoPrint 1.11+). Phase 1 done (version per printer, release alerts).
Phase 2 in progress: MarlinBuilds downloads, avrdude flashing and SD-card install done; more install
methods and PlatformIO builds next. Planned after that: configuration management with ABM's config
editor (phase 3) and printer tools: M503 settings viewer, calibration links, docs search (phase 4).
Tested on OctoPrint 2.0.2 and 1.11.8 in Docker; not yet with real hardware.
Registry listing: OctoPrint/plugins.octoprint.org#1535 (draft until the maintainer checklist is done).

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
  Binary transfer is also how `.bgcode` files get onto the printer (see "Binary G-code" below).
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
- Tested on a real AVR printer (avrdude against a real bootloader). Not tested: OctoPi.

## Phase 3: configuration management

- Get the printer's configuration: user upload of `Configuration.h`/`Configuration_adv.h`/
  `config.ini`, or from the firmware where it embeds it (`CONFIGURATION_EMBEDDING`; `M503 C` writes
  it to the printer's SD card as `mc.zip`).
- Start from an example: the matching MarlinFirmware/Configurations config for a release (the
  MarlinBuilds `Config.h` lists only the non-default options, so it is not a full config to edit).
- Migrate a configuration to the target release with Marlin's migration tooling (shared with
  MarlinWebBuild, oldest supported source version 2.0.0).
- Build it (phase 2) and install it.

### Config editor (from Auto Build Marlin)

Decided (2026-12-08): **one `schema.js`**, maintained in one place and shared by every tool that
parses configurations, tracks option dependencies (conditions) and supplies the edit forms' info:
ABM, this plugin, and the other Marlin tools that read configs.

ABM's editor is the model: options grouped by `@section`, each with its comment as help, typed
fields (switch, number, choice, text), enable/disable, filter, and edits written back into the file
so the user's own comments and layout survive.

- ABM code (`~/Projects/Maker/VSCode/AutoBuildMarlin`): `abm/js/schema.js` (~2,060 lines, parses
  `Configuration*.h` into sections/options with conditions), `abm/js/editview.js` (~1,050 lines, the
  editor UI), `abm/editor.js` (VS Code side: document sync and edits via `postMessage`).
- `schema.js` and `editview.js` are browser JavaScript; the VS Code parts (webview messaging,
  `TextDocument` edits) are what needs replacing with OctoPrint API calls and server-side file
  storage.
- Sharing: `schema.js` becomes a standalone module with no VS Code or page dependencies, its own
  tests, and a versioned published copy the tools load (where it lives and how it's published is
  still to decide). The plugin bundles a pinned copy (OctoPrint serves static assets; no build
  step) and updates it like any dependency. No forks: fixes go to the shared module.
- Option help can also link into marlinfw.org: `feeds/feed.json` has one `class: "setting"` entry
  per documented option, with a link to its anchor on the settings page.
- Frontend constraints here: OctoPrint's jQuery/Knockout/lodash 3 page, no build step today;
  ABM's code must not assume lodash 4 or newer browser APIs without checking.
- Storage: per printer profile in `<data folder>/marlin/configs/<profile>/` with history (keep the
  previous versions), so a build (phase 2) can use "this printer's config".
- Plan: (1) extract `schema.js` as the shared module, with tests, and switch ABM to it; (2)
  read-only viewer of a config in a tab sub-view; (3) editing + save; (4) build from it.

## Phase 4: printer tools

### Printer settings viewer (M503)

A sub-view of the Marlin tab: **Read settings** sends `M503` to the connected printer and shows the
answer as a readable table, so users don't need to look up what each line means.

- What Marlin sends (`MarlinSettings::report`, `src/module/settings.cpp`): one G-code per setting,
  grouped under headings, e.g. `echo:; Steps per unit:` then `echo:  M92 X80.00 Y80.00 Z400.00 E93.00`.
  `M503 S0` drops the headings and `echo:` (replayable output); use the default (S1) to get the
  headings. Older versions differ in wording, so parse the G-code lines, use headings only as labels.
  Not available when the firmware has `DISABLE_M503`; `ok` ends the reply.
- Display per command: its title and a link to its marlinfw.org page, one row per parameter with
  the parameter's description and the value (e.g. M92 X = "X steps per unit: 80.00").
- Descriptions come from marlinfw.org, which publishes them (decided 2026-12-08: no table bundled
  in the plugin). Source: MarlinDocumentation `docs/gcode/*.md` front matter (`title`, `brief`,
  `codes`, `parameters[].tag/description/values`), rendered on each G-code page; `feeds/feed.json`
  has one entry per G-code (title, excerpt, link, since, requires) with the parameter descriptions
  in its search text. To check when implementing: which published form gives per-parameter
  descriptions most reliably for the table. Cache it in the backend like the release list.
- Capture: send with OctoPrint's printer API and collect the lines until `ok`.
  Check which received-line hook works on both 1.11 and 2.0 (2.0 moved serial handling into the
  `serial_connector` plugin, as with the firmware-info hook). Not while printing.
- Also show the M115 capability lines (`Cap:...`) the same way.
- Later: compare with another reading or with the config's defaults (`M502` values), edit a value
  and `M500` to save, export as a G-code file to restore.

### Input shaping with the Resonance Tester

Decided (2026-12-21): integrate the Marlin USB Resonance Tester (David Buezas) in three parts.
It replaces the "links only" decision of 2026-12-08 for this tool.

The tester opens in **its own window**, not an iframe or a bundled copy: Web Serial needs a secure
context, and OctoPrint is usually plain http on the LAN, which makes an iframe insecure too (checked
in Chrome). `postMessage` works between the windows in both directions.

1. **Results to the printer** (done; the public tester has it since 2026-12-27,
   dbuezas/usb-Input-shaper-calibrator#13). The plugin reads the shaping settings (`M493 V`, `M503`), tells the tester which
   shapers and FTM_FS the firmware has, and gets shapers back as numbers. `shaping.py` checks them
   and makes the G-code (M493 and/or M593), which the user sees before it is sent.
   Messages: see `UI/src/host.ts` in the tester.
2. **Accelerometer on the OctoPrint host** (done but hidden: the `host_accelerometer` setting is off
   until the public tester has the `host-accelerometer` branch; tried on 2026-12-28 with a FLY ADXL345
   and a BIQU BX, OctoPrint on a Mac). `accelerometer.py`
   reads the board (230400 baud, 19 KB/s) and `tuning.py` sends the bytes over the websocket about
   20 times a second. The tab passes them to the tester's window, so any browser works.
   Reading stops when the tester is closed, or 30 s after the browser last asked for more.
   The port is opened exclusively, so OctoPrint can't take it for a printer while it's in use. It is
   NOT added to OctoPrint's blocklist: `/dev/ttyACM0` can be the printer the next time.
   The user picks the port: printers and accelerometer boards share USB IDs, so the tab doesn't guess.
3. **Sweep from the host** with the live spectrum: `M495 X S`, abort with `M496`. Sent by hand from the
   terminal it already works with part 2. Before offering it as a button, require
   firmware with MarlinFirmware/Marlin#29131 (merged 2026-12-25): without it, with standard motion, the
   move after a sweep can go the wrong way. Needs
   `RESONANCE_TEST` (off by default, 32-bit, `EMERGENCY_PARSER`). Marlin doesn't say when the sweep
   ends (5-100 Hz takes about 173 s after homing) and M115 doesn't list the feature; both can be
   added in a patch release. Not while printing; warn that it homes and shakes the machine.

Firmware: Marlin up to 2.1.3.1 can't say which shapers it was built with, and `M493 C` accepts a
missing one and then shapes nothing. MarlinFirmware/Marlin#29130 extends the `M493 V` reply:
`FTM V2 FS:1000 C:0,1,2,8` (C codes). Without it the plugin offers all shapers and says so.

### Calibration links

A "Calibration" box in the Marlin tab with these links (all checked live on 2026-12-08):

| Link | What it does |
|---|---|
| [Marlin USB Resonance Tester](https://dbuezas.github.io/usb-Input-shaper-calibrator/) (external, David Buezas) | Measures resonance with a USB accelerometer and optimizes FT_MOTION shapers. Chrome/Edge/Opera only (Web Serial); the accelerometer plugs into the computer running the browser. |
| [Input Shaping Calibration Pattern](https://marlinfw.org/tools/input_shaping/freq-calibr.html) | Generates G-code to find resonance frequencies. |
| [Ringing Tower Generator](https://marlinfw.org/tools/input_shaping/ringing-tower.html) | Generates a ringing tower as G-code with frequency steps, no slicer needed. |
| [Linear Advance Calibration Pattern](https://marlinfw.org/tools/lin_advance/k-factor.html) | Generates G-code to find the `LIN_ADVANCE` K factor. |
| [All tools](https://marlinfw.org/tools/) | The site's tools page. |

Plus the guides they go with: [Input Shaping](https://marlinfw.org/docs/features/input_shaping.html),
[Fixed-Time Motion](https://marlinfw.org/docs/features/ft_motion.html),
[Linear Advance](https://marlinfw.org/docs/features/lin_advance.html),
[PID tuning](https://marlinfw.org/docs/features/pid_tuning.html).
The Resonance Tester URL is the same one the site uses (`_data/marlin.yml` `tools.resonance_tester`).

Later ideas, not planned yet:

- The three marlinfw.org generators produce G-code; a way to send the result straight to
  OctoPrint's file list (or print it) would save a download and upload.

### Binary G-code (.bgcode)

Marlin PR #29011 (ellensp, open since 2026-12-07, not merged) adds `BINARY_GCODE`: printing
PrusaSlicer's `.bgcode` files from SD or USB drive, decoded on the printer (heatshrink + MeatPack,
CRC32 per block). 32-bit boards only. M115 reports `Cap:BINARY_GCODE:1`. Files show on the card as
8.3 `.BGC`. A plain `M28` can't upload them (it saves text lines); serial upload needs
`BINARY_FILE_TRANSFER` (`M28 B1`), sent without the transfer's own compression.

What OctoPrint does with them today (checked in OctoPrint 2.0.2's `serial_connector`; 1.11's
`comm.py` still to check):

- Uploads with an unknown extension are refused; `.gcode`, `.gco`, `.g`, `.gc~` are the machinecode
  types. Plugins add types with the `octoprint.filemanager.extension_tree` hook.
- The printer's SD file list (M20) keeps only machinecode names, so `.BGC` files on the card are
  hidden from OctoPrint.
- "Upload to SD" streams the file as text lines after `M28` (`startFileTransfer`), which would
  corrupt a binary file. Printing from OctoPrint's own storage streams lines too.
- The third-party BGCode plugin (jneilliii) converts each upload to text with libbgcode; that's the
  opposite of what a `BINARY_GCODE` printer wants.

Plan (after #29011 merges; needs binary file transfer from phase 2):

- Accept `.bgcode` / `.bgc` uploads as their own file type, **not** machinecode, so OctoPrint never
  tries to stream, analyse or text-upload them.
- **Send to printer**: upload with `M28 B1` when M115 reports both `BINARY_GCODE` and
  `BINARY_FILE_TRANSFER`; then start it on the printer (`M23`/`M24`) if asked. Explain what's
  missing when a printer lacks either.
- **Printer's card**: list and start `.BGC` files ourselves (M20, `M23`/`M24`), since OctoPrint's SD
  list hides them; progress from `M27`.
- Show the file's metadata block (print time, filament, slicer settings) and thumbnail, which
  OctoPrint's analysis can't read; the format spec and Marlin's `bgcode.py` describe the blocks.
- For printers without `BINARY_GCODE`: offer to convert to text G-code (Marlin's `bgcode.py` is
  GPL, written from the spec; needs `heatshrink2`, a compiled package: check wheels for the Pi).
- Coexist with the BGCode plugin: detect it and avoid registering the same extensions twice.
- Why accepting the extension isn't enough: OctoPrint reads every line it streams and acts on it.
  2.0.2's `serial_connector` strips comments, applies the G-code hooks, and tracks state from the
  commands it sends (`T`, `G28`, `G0`/`G1`, `G90`/`G91`, `M82`/`M83`, `M104`/`M109`, `M140`/`M190`,
  `M106`/`M107`, `M73`, `M114`, ...); its analysis and the G-code viewer read the file too. A binary
  file can't go through that, so `.bgcode` prints only from the printer's card. OctoPrint then knows
  only what the printer reports: progress from `M27` (bytes of decoded G-code, per #29011),
  temperatures and position from the usual reports. No viewer, layer or tool tracking; our metadata
  block reading gives back the time and filament estimates and the thumbnail.
- To check: the extension hook and upload path on 1.11; how the Files list shows a non-printable
  type; whether `M28 B1` can be driven while OctoPrint holds the port (else disconnect, transfer,
  reconnect, as the avrdude flash does).

### Documentation search (from Auto Build Marlin)

ABM's Docs panel (`abm/docs.js`, `abm/js/docsview.js`) downloads `https://marlinfw.org/feeds/feed.json`
(about 2,300 entries: title, excerpt, link, group, class, since) and filters it as the user types,
listing results with links to the site.

- The feed allows cross-origin requests (`Access-Control-Allow-Origin: *`), so the browser can load
  it directly; or the backend caches it like the release list (works when only the Pi is online).
- A search box in the Marlin tab, plus context links from the other views (a G-code in M503, an
  option in the config editor) into the same results.
- Reuse ABM's matching code rather than rewriting it.

## Order (proposed)

1. Finish phase 2 basics: remaining install methods, "flash on port", PlatformIO build.
2. Small, independent wins that can ship any time: calibration links, docs search, M503 viewer.
3. Phase 3: shared `schema.js`, config viewer, editor, build from it.
4. Resonance Tester parts 2 and 3 (accelerometer on the host, sweep from the host).

## Open questions

- Minimum OctoPrint / Python: currently `>=3.7` (OctoPi 0.18). Raise to 3.9 if that is too limiting.
- Should "newest stable" be suggested for vendor builds at all, or only same-line updates?
- Registry: listing PR OctoPrint/plugins.octoprint.org#1535 opened as a draft (`extras/marlin.md`).
- Bundle avrdude (e.g. PlatformIO's tool-avrdude package) or keep asking users to install it?
- Shared `schema.js`: where it lives (own repo, or in ABM) and how tools get versioned copies.

Answered 2026-12-08: G-code descriptions come from marlinfw.org; one shared `schema.js` for all
config-parsing tools. Answered 2026-12-21: the Resonance Tester gets integrated in three parts.

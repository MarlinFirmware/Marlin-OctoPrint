"""
Apply development settings to the dev OctoPrint (see dev/compose.yml). Runs before OctoPrint starts.

- Unbundled, unminified, uncached web assets, so JS/template edits show on a browser reload.
- The bundled virtual printer, answering M115 like Marlin (VIRTUAL_FIRMWARE), as a test printer.
"""

import os
import sys

from octoprint.settings import settings

M115 = (
    "FIRMWARE_NAME:{firmware_name}"
    " SOURCE_CODE_URL:github.com/MarlinFirmware/Marlin"
    " PROTOCOL_VERSION:1.0"
    " MACHINE_TYPE:Virtual Marlin"
    " EXTRUDER_COUNT:1"
    " UUID:cede2a2f-41a2-4748-9b12-c55c62f367ff"
)

s = settings(init=True, basedir=sys.argv[1])

s.setBoolean(["devel", "webassets", "bundle"], False)
s.setBoolean(["devel", "webassets", "minify"], False)
s.setBoolean(["devel", "cache", "enabled"], False)

# Plugin settings have no defaults outside the running plugin, so they must be forced or set() drops them.
vp = ["plugins", "virtual_printer"]
s.setBoolean(vp + ["enabled"], True, force=True)
s.set(vp + ["firmwareName"], os.environ.get("VIRTUAL_FIRMWARE", "Marlin 2.1.2.5"), force=True)
s.set(vp + ["m115FormatString"], M115, force=True)

s.save()
print("[dev] Development settings applied")

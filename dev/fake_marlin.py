#!/usr/bin/env python3
"""
A pretend Marlin printer on a pseudo-terminal, for testing serial-port features (like flashing)
in the dev OctoPrint without hardware. Run inside the container:

    docker exec -d mh-octo-octoprint-1 python /plugin-src/dev/fake_marlin.py

It creates /tmp/ttyFAKEMARLIN (add it to OctoPrint's serial ports with
`serial.additionalPorts: ["/tmp/ttyFAKEMARLIN"]`) and answers like Marlin: "ok" to everything,
M115 with FIRMWARE_NAME/MACHINE_TYPE, M105 with temperatures. The version it reports is read
from /tmp/fake_marlin_version on each M115, so dev/fake_avrdude.py can "flash" a new version.

Environment: FAKE_MACHINE_TYPE (default "SOVOL SV03"), FAKE_VERSION (default "2.1.2.5").
"""

import os
import pty
import re
import select
import time
import tty

LINK = "/tmp/ttyFAKEMARLIN"
VERSION_FILE = "/tmp/fake_marlin_version"
MACHINE = os.environ.get("FAKE_MACHINE_TYPE", "SOVOL SV03")


def version():
    try:
        with open(VERSION_FILE) as f:
            return f.read().strip() or "2.1.2.5"
    except IOError:
        return os.environ.get("FAKE_VERSION", "2.1.2.5")


def reply(line):
    cmd = re.sub(r"^N\d+\s+", "", line.split("*")[0]).strip()
    word = cmd.split(" ")[0].upper() if cmd else ""
    if word == "M115":
        return (
            "FIRMWARE_NAME:Marlin {} (Nov 26 2026 12:00:00) SOURCE_CODE_URL:github.com/MarlinFirmware/Marlin "
            "PROTOCOL_VERSION:1.0 MACHINE_TYPE:{} EXTRUDER_COUNT:1 UUID:5e7a1c3b-0000-4000-8000-fa4e3a271e01\n"
            "Cap:EEPROM:1\nCap:AUTOREPORT_TEMP:0\nok\n".format(version(), MACHINE)
        )
    if word == "M105":
        return "ok T:21.0 /0.0 B:20.5 /0.0 @:0 B@:0\n"
    return "ok\n"


def main():
    master, slave = pty.openpty()
    tty.setraw(slave)
    name = os.ttyname(slave)
    if os.path.lexists(LINK):
        os.remove(LINK)
    os.symlink(name, LINK)
    print("Fake Marlin {} ({}) on {} -> {}".format(version(), MACHINE, LINK, name), flush=True)

    buf = b""
    while True:
        r, _, _ = select.select([master], [], [], 1.0)
        if not r:
            continue
        try:
            data = os.read(master, 1024)
        except OSError:
            time.sleep(0.2)  # no client on the slave side right now
            continue
        buf += data
        while b"\n" in buf:
            raw, buf = buf.split(b"\n", 1)
            line = raw.decode("ascii", "replace").strip()
            if line:
                os.write(master, reply(line).encode("ascii"))


if __name__ == "__main__":
    main()

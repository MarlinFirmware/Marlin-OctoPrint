#!/usr/bin/env python3
"""
A pretend avrdude for testing the plugin's flashing flow without hardware.

Set Settings > Marlin > avrdude path to /plugin-src/dev/fake_avrdude.py. It checks its arguments
look like an avrdude upload, prints avrdude-style progress, and writes the version found in the
.hex path's release (or FAKE_FLASH_VERSION) to /tmp/fake_marlin_version, which
dev/fake_marlin.py then reports in M115. FAKE_AVRDUDE_FAIL=1 makes it fail like a board that
doesn't answer.
"""

import os
import sys
import time

args = sys.argv[1:]
print("avrdude: fake avrdude for OctoPrint-Marlin development", file=sys.stderr, flush=True)
print("avrdude: args: " + " ".join(args), file=sys.stderr, flush=True)

need = ["-p", "-c", "-b", "-P", "-U"]
missing = [a for a in need if a not in args]
if missing:
    print("avrdude: missing " + " ".join(missing), file=sys.stderr)
    sys.exit(2)

upload = args[args.index("-U") + 1]
path = upload.split(":", 2)[2].rsplit(":", 1)[0]
if not os.path.isfile(path):
    print("avrdude: can't open input file {}: No such file or directory".format(path), file=sys.stderr)
    sys.exit(1)

if os.environ.get("FAKE_AVRDUDE_FAIL") or os.path.exists("/tmp/fake_avrdude_fail"):
    time.sleep(1)
    print("avrdude: stk500v2_ReceiveMessage(): timeout", file=sys.stderr)
    print("avrdude: stk500v2_getsync(): timeout communicating with programmer", file=sys.stderr)
    sys.exit(1)

size = os.path.getsize(path)
print("avrdude: AVR device initialized and ready to accept instructions", file=sys.stderr, flush=True)
print("avrdude: reading input file \"{}\" ({} bytes)".format(path, size), file=sys.stderr, flush=True)
for step in ("Writing", "Reading"):
    for i in range(5):
        time.sleep(0.2)
        print("{} | {}{} | {}%".format(step, "#" * (10 * (i + 1)), " " * (50 - 10 * (i + 1)), 20 * (i + 1)), file=sys.stderr, flush=True)
print("avrdude: verifying ... {} bytes of flash verified".format(size), file=sys.stderr, flush=True)

version = os.environ.get("FAKE_FLASH_VERSION", "2.1.3")
with open("/tmp/fake_marlin_version", "w") as f:
    f.write(version)
print("avrdude done.  Thank you.", file=sys.stderr, flush=True)

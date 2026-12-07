# coding=utf-8
"""
Installing firmware on a board: which methods apply to a build, and running the tools.

Methods, staged (see docs/ROADMAP.md):
  avrdude    AVR boards: write the .hex through the printer's USB serial port (bootloader)
  sdcard     everything with an SD-card bootloader: the user saves the binary, with the exact file
             name the bootloader expects, and copies it to the printer's SD card    (later: Marlin
             binary file transfer to the SD card when the firmware reports it)
  later      stm32flash / DFU / USB-drive boards

No OctoPrint imports here, so it can be tested with plain pytest.
"""

import os
import shutil
import subprocess
import threading
import time

# PlatformIO env -> (mcu, avrdude programmer, baud). From Marlin ini/avr.ini (upload_speed
# overrides) and the platform-atmelavr board files (build.mcu, upload.protocol, upload.speed).
AVR_ENVS = {
    "mega2560": ("atmega2560", "wiring", 115200),
    "mega2560ext": ("atmega2560", "wiring", 115200),
    "MightyBoard2560": ("atmega2560", "wiring", 57600),
    "rambo": ("atmega2560", "wiring", 115200),
    "mega1280": ("atmega1280", "arduino", 57600),
    "mega1281": ("atmega1281", "arduino", 57600),
    "MightyBoard1280": ("atmega1280", "arduino", 57600),
    "sanguino644p": ("atmega644p", "arduino", 115200),
    "sanguino1284p": ("atmega1284p", "arduino", 115200),
    "sanguino1284p_optimized": ("atmega1284p", "arduino", 115200),
    "melzi": ("atmega1284p", "arduino", 57600),
    "melzi_optimized": ("atmega1284p", "arduino", 57600),
    "melzi_optiboot": ("atmega1284p", "arduino", 115200),
    "melzi_optiboot_optimized": ("atmega1284p", "arduino", 115200),
}

# Serial ports that aren't a board's USB serial, so avrdude can't reach a bootloader through them
_NOT_SERIAL = ("VIRTUAL", "socket://", "rfc2217://", "loop://")


def is_avr_build(env, filename):
    return env in AVR_ENVS and (filename or "").lower().endswith(".hex")


def is_flashable_port(port):
    return bool(port) and not any(port.startswith(p) for p in _NOT_SERIAL)


def install_methods(env, filename):
    """Install methods for a downloaded build, best first."""
    methods = []
    if is_avr_build(env, filename):
        methods.append("avrdude")
    if not (filename or "").lower().endswith(".hex"):
        methods.append("sdcard")
    return methods


def find_avrdude(configured=None):
    """The avrdude to use: the configured path if it exists, else one on PATH, else None."""
    if configured:
        return configured if os.path.isfile(configured) and os.access(configured, os.X_OK) else None
    return shutil.which("avrdude")


def avrdude_args(avrdude, env, port, hex_path, config_file=None):
    """
    The avrdude command line for an AVR env, the same flags PlatformIO uses:
    -D (no chip erase; the bootloader does it), verify on (default).
    """
    mcu, programmer, baud = AVR_ENVS[env]
    args = [avrdude, "-v", "-p", mcu, "-c", programmer, "-b", str(baud), "-D", "-P", port]
    if config_file:
        args += ["-C", config_file]
    args += ["-U", "flash:w:{}:i".format(hex_path)]
    return args


def run_tool(args, on_line=None, timeout=300, env=None):
    """
    Run a flashing tool, passing each output line (stdout and stderr merged) to on_line.
    Returns (returncode, last_lines). A timeout kills the tool and returns code -9.
    """
    tail = []
    proc = subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        universal_newlines=True,
        bufsize=1,
        env=env,
    )

    def reader():
        for raw in proc.stdout:
            line = raw.rstrip("\r\n")
            tail.append(line)
            del tail[:-50]
            if on_line:
                try:
                    on_line(line)
                except Exception:
                    pass

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    deadline = time.time() + timeout
    while proc.poll() is None:
        if time.time() > deadline:
            proc.kill()
            proc.wait()
            t.join(2)
            tail.append("Timed out after {} s".format(timeout))
            return -9, tail
        time.sleep(0.1)
    t.join(5)
    return proc.returncode, tail

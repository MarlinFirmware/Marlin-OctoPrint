"""Install methods and tool running (pure Python; uses a fake avrdude script, no hardware)."""

import os
import stat
import sys

import pytest

from flashing import (
    AVR_ENVS,
    avrdude_args,
    find_avrdude,
    install_methods,
    is_flashable_port,
    run_tool,
)


def test_methods():
    assert install_methods("mega2560", "firmware.hex") == ["avrdude"]
    assert install_methods("STM32F103RC_creality", "firmware-20261126-025431.bin") == ["sdcard"]
    assert install_methods("mks_robin_nano_v1v2", "Robin_nano35.bin") == ["sdcard"]
    assert install_methods("at90usb1286_dfu", "firmware.hex") == []  # not a serial-bootloader AVR (yet)
    assert install_methods(None, "firmware.hex") == []  # 2.1.2.5 layout: env unknown


def test_avrdude_args_mega2560():
    args = avrdude_args("/usr/bin/avrdude", "mega2560", "/dev/ttyUSB0", "/data/firmware.hex")
    assert args == [
        "/usr/bin/avrdude", "-v", "-p", "atmega2560", "-c", "wiring", "-b", "115200", "-D",
        "-P", "/dev/ttyUSB0", "-U", "flash:w:/data/firmware.hex:i",
    ]


@pytest.mark.parametrize("env, baud", [("melzi", "57600"), ("melzi_optiboot", "115200"), ("MightyBoard2560", "57600")])
def test_avrdude_baud_overrides(env, baud):
    args = avrdude_args("avrdude", env, "/dev/ttyACM0", "f.hex")
    assert args[args.index("-b") + 1] == baud


def test_avr_table_shape():
    for env, (mcu, prog, baud) in AVR_ENVS.items():
        assert mcu.startswith("atmega") and prog in ("wiring", "arduino") and baud in (57600, 115200)


@pytest.mark.parametrize("port, ok", [("/dev/ttyUSB0", True), ("COM3", True), ("VIRTUAL", False),
                                      ("socket://host.docker.internal:8199", False), (None, False)])
def test_flashable_port(port, ok):
    assert is_flashable_port(port) is ok


def fake_tool(tmp_path, body):
    path = tmp_path / "fake-avrdude"
    path.write_text("#!{}\nimport sys, time\n{}\n".format(sys.executable, body))
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def test_run_tool_streams_lines(tmp_path):
    tool = fake_tool(tmp_path, "print('Writing | ####', flush=True); sys.stderr.write('avrdude done.  Thank you.\\n'); sys.exit(0)")
    lines = []
    rc, tail = run_tool([tool], on_line=lines.append)
    assert rc == 0
    assert lines == ["Writing | ####", "avrdude done.  Thank you."]


def test_run_tool_failure_code(tmp_path):
    tool = fake_tool(tmp_path, "print('stk500v2_getsync(): timeout communicating with programmer'); sys.exit(1)")
    rc, tail = run_tool([tool])
    assert rc == 1 and "timeout" in tail[-1]


def test_run_tool_timeout(tmp_path):
    tool = fake_tool(tmp_path, "time.sleep(30)")
    rc, tail = run_tool([tool], timeout=1)
    assert rc == -9 and "Timed out" in tail[-1]


def test_find_avrdude(tmp_path):
    tool = fake_tool(tmp_path, "pass")
    assert find_avrdude(tool) == tool
    assert find_avrdude(str(tmp_path / "missing")) is None

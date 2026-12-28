# coding=utf-8
"""
Input shaping: read what the printer's firmware has, and turn measured shapers into G-code.

The shapers come from the Marlin USB Resonance Tester (https://github.com/dbuezas/usb-Input-shaper-calibrator),
which the Marlin tab opens in its own window. It sends numbers, not G-code: they are checked here
and the G-code is made here, for what this firmware has.

Two input shaping systems in Marlin:
  Fixed-Time Motion (FT_MOTION)    M493, all shaper types, only works while FT Motion is on
  Standard motion (INPUT_SHAPING)  M593, ZV only

No OctoPrint imports here, so it can be tested with plain pytest.
"""

import re
from urllib.parse import urlparse

# Opened in its own window: Web Serial needs https, and OctoPrint usually has plain http
DEFAULT_TESTER_URL = "https://dbuezas.github.io/usb-Input-shaper-calibrator/"

# M493 C<code>, see ftMotionShaper_t in Marlin/src/module/ft_motion/shaping.h
SHAPER_CODES = {"zv": 1, "zvd": 2, "zvdd": 3, "zvddd": 4, "ei": 5, "2hei": 6, "3hei": 7, "mzv": 8}
SHAPER_NAMES = {code: name.upper() for name, code in SHAPER_CODES.items()}
SHAPER_NAMES[0] = "None"
EI_TYPES = ("ei", "2hei", "3hei")
AXES = ("x", "y", "z")

MIN_FREQ = 20.0  # FTM_MIN_SHAPE_FREQ
MAX_ZETA = 0.25  # FTM_MAX_DAMPENING
DEFAULT_FTM_FS = 1000

# M503 has the settings of both systems. M118 marks the end of the replies.
END_MARK = "marlin-shaping-end"
READ_COMMANDS = ("M493 V", "M503", "M118 " + END_MARK)

_RE_FTM = re.compile(r"\bFTM V(\d+)(?:.*? FS:(\d+))?(?:.*? C:([\d,]+))?")
_RE_SETTING = re.compile(r"^(?:echo:)?\s*(M493|M593)\s+(.*)$")
_RE_PARAM = re.compile(r"([A-Z])(-?\d+(?:\.\d+)?)?")


def clean_tester_url(value):
    """The address of the tester from the settings, or the default if it isn't a web address."""
    url = str(value or "").strip()
    try:
        parts = urlparse(url)
        valid = parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        valid = False
    return url if valid else DEFAULT_TESTER_URL


def parse_report(lines):
    """
    What the replies to READ_COMMANDS say:
      ftm       None, or {"version", "active", "fs", "shapers", "axes": {"x": {"code", "freq", "zeta", "vtol"}}}
                "fs" and "shapers" (M493 C codes) are None if the firmware doesn't report them
      standard  {"x": {"freq", "zeta"}} for the axes with M593 input shaping
    """
    ftm = None
    standard = {}

    def get_ftm():
        return ftm or {"version": 1, "active": False, "fs": None, "shapers": None, "axes": {}}

    for line in lines:
        line = line.strip()
        m = _RE_FTM.search(line)
        if m:
            ftm = get_ftm()
            ftm["version"] = int(m.group(1))
            ftm["fs"] = int(m.group(2)) if m.group(2) else None
            if m.group(3):
                ftm["shapers"] = [int(c) for c in m.group(3).split(",") if c and c != "0"]
            continue

        m = _RE_SETTING.match(line)
        if not m:
            continue
        params = {k: float(v) if v else None for k, v in _RE_PARAM.findall(m.group(2))}
        axis = next((a for a in AXES if a.upper() in params), None)
        if m.group(1) == "M493":
            ftm = get_ftm()
            if params.get("S") is not None:
                ftm["active"] = params["S"] != 0
            if axis:
                ftm["axes"][axis] = {
                    "code": int(params.get("C") or 0),
                    "freq": params.get("A"),
                    "zeta": params.get("I"),
                    "vtol": params.get("Q"),
                }
        elif axis:
            standard[axis] = {"freq": params.get("F"), "zeta": params.get("D")}

    return {"ftm": ftm, "standard": standard}


def available_shapers(report):
    """M493 C codes this firmware can run, or None if it doesn't say (or nothing was read)."""
    if not report:
        return None
    if report["ftm"]:
        return report["ftm"]["shapers"]
    return [SHAPER_CODES["zv"]] if report["standard"] else None


def _number(value, low, high, what):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ValueError("{} must be from {:g} to {:g}".format(what, low, high))
    return float(value)


def clean_results(results, ftm_fs=None):
    """Check the shapers that came from the browser. Raises ValueError."""
    if not isinstance(results, dict) or not results:
        raise ValueError("No shapers")
    max_freq = (ftm_fs or DEFAULT_FTM_FS) / 2.0
    clean = {}
    for axis, r in results.items():
        if axis not in AXES or not isinstance(r, dict) or r.get("type") not in SHAPER_CODES:
            raise ValueError("Unknown axis or shaper")
        clean[axis] = {
            "type": r["type"],
            "freq": _number(r.get("fHz"), MIN_FREQ, max_freq, "Frequency"),
            "zeta": _number(r.get("zeta"), 0, MAX_ZETA, "Damping"),
        }
        if r["type"] in EI_TYPES:
            clean[axis]["vtol"] = _number(r.get("vtol"), 0, 1, "Vibration tolerance")
    return clean


def plan(results, report, enable_ftm=False, save=False):
    """
    G-code that sets cleaned results on a printer with this report:
      {"commands": [...], "problems": [{"axis", "reason"}], "ftm_off": bool}
    Problem reasons: "shaper" (this firmware doesn't have it), "axis" (no shaping on this axis),
    "zv_only" (standard motion only has ZV).
    """
    ftm, standard = report["ftm"], report["standard"]
    commands, problems = [], []
    for axis in AXES:
        r = results.get(axis)
        if not r:
            continue
        code = SHAPER_CODES[r["type"]]
        reason = None
        done = False
        if ftm:
            if axis not in ftm["axes"]:
                reason = "axis"
            elif ftm["shapers"] is not None and code not in ftm["shapers"]:
                reason = "shaper"
            else:
                # C goes first: Marlin refuses A and I for an axis without a shaper
                command = "M493 {} C{} A{:.1f} I{:.3f}".format(axis.upper(), code, r["freq"], r["zeta"])
                if "vtol" in r:
                    command += " Q{:.3f}".format(r["vtol"])
                commands.append(command)
                done = True
        if axis in standard:
            if r["type"] == "zv":
                commands.append("M593 {} F{:.1f} D{:.3f}".format(axis.upper(), r["freq"], r["zeta"]))
                done = True
            elif not ftm:
                reason = "zv_only"
        elif not ftm:
            reason = "axis"
        if not done:
            problems.append({"axis": axis, "reason": reason})

    uses_ftm = any(c.startswith("M493") for c in commands)
    if uses_ftm and enable_ftm and not ftm["active"]:
        commands.append("M493 S1")
    if commands and save:
        commands.append("M500")
    return {
        "commands": commands,
        "problems": problems,
        "ftm_off": uses_ftm and not ftm["active"],
    }

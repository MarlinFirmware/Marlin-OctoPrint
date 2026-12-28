import pytest
import shaping

# M503 lines as Marlin sends them, with other settings around
M503 = [
    "echo:; Linear Units:",
    "echo:  G21 ; (mm)",
    "echo:  M203 X500.00 Y500.00 Z5.00 E25.00",
    "echo:; Input Shaping:",
    "echo:  M593 X F40.00 D0.15",
    "echo:  M593 Y F0.00 D0.15",
    "echo:; Fixed-Time Motion:",
    "echo:  M493 S0 H1",
    "echo:  M493 X C8 A37.00 I0.10 Q0.05",
    "echo:  M493 Y C0 A37.00 I0.10 Q0.05",
]
END = ["ok", shaping.END_MARK]
RESULTS = {"x": {"type": "mzv", "fHz": 55.5, "zeta": 0.1, "vtol": 0.05}}


def report(first="FTM V2 FS:2000 C:0,1,8", lines=M503):
    return shaping.parse_report([first] + lines + END)


def plan(results, rep, **kwargs):
    return shaping.plan(shaping.clean_results(results), rep, **kwargs)


def test_report():
    r = report()
    assert r["ftm"]["version"] == 2
    assert r["ftm"]["fs"] == 2000
    assert r["ftm"]["shapers"] == [1, 8]
    assert r["ftm"]["active"] is False
    assert r["ftm"]["axes"]["x"] == {"code": 8, "freq": 37.0, "zeta": 0.1, "vtol": 0.05}
    assert r["standard"] == {"x": {"freq": 40.0, "zeta": 0.15}, "y": {"freq": 0.0, "zeta": 0.15}}
    assert shaping.available_shapers(r) == [1, 8]


def test_report_without_shaper_list():
    r = report("FTM V2")
    assert r["ftm"]["shapers"] is None and r["ftm"]["fs"] is None
    assert shaping.available_shapers(r) is None


def test_report_standard_motion_only():
    r = report('echo:Unknown command: "M493 V"', M503[:6])
    assert r["ftm"] is None
    assert shaping.available_shapers(r) == [1]


def test_report_nothing():
    r = report('echo:Unknown command: "M493 V"', M503[:3])
    assert r == {"ftm": None, "standard": {}}
    assert shaping.available_shapers(r) is None
    assert plan(RESULTS, r)["problems"] == [{"axis": "x", "reason": "axis"}]


def test_plan_ftm():
    p = plan(RESULTS, report())
    assert p == {"commands": ["M493 X C8 A55.5 I0.100"], "problems": [], "ftm_off": True}
    p = plan(RESULTS, report(), enable_ftm=True, save=True)
    assert p["commands"] == ["M493 X C8 A55.5 I0.100", "M493 S1", "M500"]


def test_plan_zv_sets_both_systems():
    p = plan({"x": {"type": "zv", "fHz": 40, "zeta": 0.1}}, report())
    assert p["commands"] == ["M493 X C1 A40.0 I0.100", "M593 X F40.0 D0.100"]


def test_plan_ei_has_vtol():
    p = plan({"y": {"type": "ei", "fHz": 40, "zeta": 0.1, "vtol": 0.05}}, report("FTM V2"))
    assert p["commands"] == ["M493 Y C5 A40.0 I0.100 Q0.050"]


def test_plan_problems():
    ei = {"type": "ei", "fHz": 40, "zeta": 0.1, "vtol": 0.05}
    p = plan({"x": ei, "z": ei}, report(), enable_ftm=True, save=True)
    assert p["commands"] == []
    assert p["problems"] == [{"axis": "x", "reason": "shaper"}, {"axis": "z", "reason": "axis"}]
    p = plan({"x": ei}, report("", M503[:6]))
    assert p["problems"] == [{"axis": "x", "reason": "zv_only"}]


@pytest.mark.parametrize(
    "results",
    [
        None,
        {},
        [],
        {"e": RESULTS["x"]},
        {"x": "M112"},
        {"x": dict(RESULTS["x"], type="M112")},
        {"x": dict(RESULTS["x"], fHz="55\nM112")},
        {"x": dict(RESULTS["x"], fHz=True)},
        {"x": dict(RESULTS["x"], fHz=5)},
        {"x": dict(RESULTS["x"], fHz=501)},
        {"x": dict(RESULTS["x"], fHz=float("nan"))},
        {"x": dict(RESULTS["x"], zeta=0.5)},
        {"x": {"type": "ei", "fHz": 40, "zeta": 0.1}},
    ],
)
def test_bad_results(results):
    with pytest.raises(ValueError):
        shaping.clean_results(results)


@pytest.mark.parametrize("url", ["https://example.com/tester/", "http://192.168.1.5:4173/"])
def test_tester_url_kept(url):
    assert shaping.clean_tester_url(" " + url + " ") == url


@pytest.mark.parametrize("url", [None, "", "  ", "example.com", "javascript:alert(1)", "ftp://example.com/", "http://", "http://[bad"])
def test_tester_url_default(url):
    assert shaping.clean_tester_url(url) == shaping.DEFAULT_TESTER_URL

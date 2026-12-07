"""MarlinBuilds catalog, config parsing, matching and download (pure Python; no network)."""

import hashlib
import io
import json
import os
import zipfile

import pytest

from builds import (
    BuildsCatalog,
    config_summary,
    download_build,
    match_configs,
    match_score,
    parse_config,
    parse_tree,
    raw_url,
    release_of_branch,
)

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def tree(release):
    with open(os.path.join(FIX, "builds-tree-{}.json".format(release))) as f:
        return json.load(f)["tree"]


def by_key(builds):
    return {(b["config"], b["env"]): b for b in builds}


# ~~ parse_tree


def test_tree_213_env_folders():
    b = by_key(parse_tree(tree("2.1.3")))
    neo = b[("Creality/Ender-3 V2 Neo/CrealityV422", "STM32F103RC_creality")]
    assert neo["vendor"] == "Creality" and neo["model"] == "Ender-3 V2 Neo" and neo["variant"] == "CrealityV422"
    assert neo["config_file"].endswith("/CrealityV422/Config.h")
    # Several dated rebuilds: newest first, each with its checksum file
    assert [f["stamp"] for f in neo["files"]] == ["20261126025431", "20261126015254", "20261123162932"]
    assert neo["files"][0]["sha_path"].endswith("firmware-20261126-025431.bin.sha256.txt")


def test_tree_avr_hex_checksum():
    b = by_key(parse_tree(tree("2.1.3")))
    migbot = b[("3DFabXYZ/Migbot", "mega2560")]
    assert migbot["files"][0]["name"] == "firmware.zip"
    assert migbot["files"][0]["sha_path"].endswith("firmware.hex.sha256.txt")
    assert migbot["variant"] == ""


def test_tree_json_config_marker():
    b = by_key(parse_tree(tree("2.1.3")))
    s1 = [k for k in b if k[0] == "Creality/Ender-3 S1/STM32F1"]
    assert s1 and b[s1[0]]["config_file"].endswith("marlin_config.json")


def test_tree_board_named_zips():
    b = by_key(parse_tree(tree("2.1.3")))
    vyper = b[("AnyCubic/Vyper", "trigorilla_v006")]
    assert vyper["files"][0]["name"] == "main_board_20261126_025517.zip"  # "_" separated stamps too
    kp3s = [v for k, v in b.items() if k[0].startswith("Kingroon/KP3S")]
    assert any(f["name"] == "Robin_nano35.zip" for v in kp3s for f in v["files"])


def test_tree_simulator_skipped():
    assert not any(b["vendor"] == "Simulator" for b in parse_tree(tree("2.1.3")))


def test_tree_21210_config_ini():
    b = by_key(parse_tree(tree("2.1.2.10")))
    sv03 = b[("Sovol/SV-03", "mega2560")]
    assert sv03["config_file"] == "builds/Sovol/SV-03/config.ini"


def test_tree_2125_no_env_folder():
    builds = parse_tree(tree("2.1.2.5"))
    hep = [b for b in builds if b["config"] == "BQ/Hephestos_2"]
    assert hep and hep[0]["env"] is None and hep[0]["files"][0]["name"] == "firmware.zip"


def test_release_of_branch():
    assert release_of_branch("release-2.1.3") == "2.1.3"
    assert release_of_branch("release-2.1.3-b3") == "2.1.3-b3"
    assert release_of_branch("main") is None


def test_raw_url_quotes_spaces():
    assert raw_url("release-2.1.3", "builds/Creality/Ender-3 V2 Neo/Config.h") == (
        "https://raw.githubusercontent.com/MarlinFirmware/MarlinBuilds/release-2.1.3/builds/Creality/Ender-3%20V2%20Neo/Config.h"
    )


# ~~ Config files


def read(name):
    with open(os.path.join(FIX, name)) as f:
        return f.read()


def test_config_h():
    s = config_summary(parse_config(read("Config.h"), "Config.h"))
    assert s["motherboard"] == "BOARD_CREALITY_V422"
    assert s["machine_name"] == "Ender-3 V2 Neo"
    assert s["serial_port"] == "1" and s["baudrate"] == "115200"


def test_config_ini():
    s = config_summary(parse_config(read("config.ini"), "config.ini"))
    assert s["motherboard"] == "BOARD_RAMPS_CREALITY"
    assert s["machine_name"] == "SOVOL SV03"
    assert s["baudrate"] == "250000" and s["sdsupport"] is True


def test_config_json():
    s = config_summary(parse_config(read("marlin_config.json"), "marlin_config.json"))
    assert s["motherboard"] == "BOARD_CREALITY_V24S1_301"


def test_config_ini_off_values():
    opts = parse_config("[config:basic]\nsdsupport = off\nbinary_file_transfer = on\n", "config.ini")
    s = config_summary(opts)
    assert s["sdsupport"] is False and s["binary_file_transfer"] is True


# ~~ Matching


@pytest.mark.parametrize(
    "machine_type, best",
    [
        ("Ender-3 V2 Neo", "Creality/Ender-3 V2 Neo"),
        ("SOVOL SV03", "Sovol/SV-03"),
        ("Vyper", "AnyCubic/Vyper"),
    ],
)
def test_match_best(machine_type, best):
    builds = parse_tree(tree("2.1.3")) + parse_tree(tree("2.1.2.10"))
    ranked = match_configs(machine_type, builds)
    assert ranked[0]["config"].startswith(best)


def test_match_nothing_for_generic_names():
    builds = parse_tree(tree("2.1.3"))
    assert match_configs("3D Printer", builds) == []
    assert match_configs("", builds) == []


def test_match_score_exact_beats_partial():
    exact = {"vendor": "Creality", "model": "Ender-3 V2 Neo", "variant": ""}
    partial = {"vendor": "Creality", "model": "Ender-3 V2", "variant": ""}
    assert match_score("Ender-3 V2 Neo", exact) == 100
    assert match_score("Ender-3 V2 Neo", partial) < 100


# ~~ Download


class Resp:
    def __init__(self, status, content=b""):
        self.status_code = status
        self.content = content
        self.text = content.decode("utf-8", "replace")


class Session:
    def __init__(self, routes):
        self.routes = routes
        self.urls = []

    def get(self, url, params=None, timeout=None, headers=None):
        self.urls.append(url)
        r = self.routes.get(url)
        if r is None:
            return Resp(404)
        return r


def make_zip(name, data):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(name, data)
    return buf.getvalue()


BIN = b"\x00firmware-bytes" * 100
FILE = {
    "name": "firmware-20261126-025431.zip",
    "path": "builds/X/Y/env/firmware-20261126-025431.zip",
    "sha_path": "builds/X/Y/env/firmware-20261126-025431.bin.sha256.txt",
}


def routes(sha_text):
    return {
        raw_url("release-2.1.3", FILE["path"]): Resp(200, make_zip("firmware-20261126-025431.bin", BIN)),
        raw_url("release-2.1.3", FILE["sha_path"]): Resp(200, sha_text.encode()),
    }


def test_download_verified(tmp_path):
    sha = hashlib.sha256(BIN).hexdigest()
    info = download_build(Session(routes("X/Y\n" + sha + "\n")), "release-2.1.3", FILE, str(tmp_path))
    assert info["name"] == "firmware-20261126-025431.bin"  # name inside the zip is kept
    assert info["verified"] is True and info["sha256"] == sha
    assert open(info["path"], "rb").read() == BIN


def test_download_checksum_mismatch(tmp_path):
    with pytest.raises(IOError, match="Checksum mismatch"):
        download_build(Session(routes("X/Y\n" + "0" * 64)), "release-2.1.3", FILE, str(tmp_path))
    assert not os.listdir(str(tmp_path))  # nothing left behind


def test_download_no_checksum(tmp_path):
    f = dict(FILE, sha_path=None)
    info = download_build(Session(routes("")), "release-2.1.3", f, str(tmp_path))
    assert info["verified"] is None


def test_download_http_error(tmp_path):
    with pytest.raises(IOError, match="HTTP 404"):
        download_build(Session({}), "release-2.1.3", FILE, str(tmp_path))


# ~~ BuildsCatalog caching


class JsonResp(Resp):
    def __init__(self, status, body):
        Resp.__init__(self, status, json.dumps(body).encode())
        self._body = body

    def json(self):
        return self._body


BRANCHES = [
    {"name": "main", "commit": {"sha": "m"}},
    {"name": "release-2.1.2.10", "commit": {"sha": "a"}},
    {"name": "release-2.1.3-b1", "commit": {"sha": "b1"}},
    {"name": "release-2.1.3", "commit": {"sha": "c"}},
    {"name": "release-2.1.3-b3", "commit": {"sha": "b"}},
    {"name": "release-2.1.2.5", "commit": {"sha": "d"}},
]


class ApiSession(Session):
    def get(self, url, params=None, timeout=None, headers=None):
        self.urls.append(url)
        if url.endswith("/branches"):
            return JsonResp(200, BRANCHES)
        if url.endswith("/git/trees/c"):
            return JsonResp(200, {"truncated": False, "tree": tree("2.1.3")})
        return Resp(404)


def test_catalog_releases_sorted_and_cached(tmp_path):
    session = ApiSession({})
    cat = BuildsCatalog(str(tmp_path), session=session)
    rel = cat.releases(now=1000)
    assert [r["release"] for r in rel["releases"]] == ["2.1.3", "2.1.3-b3", "2.1.3-b1", "2.1.2.10", "2.1.2.5"]
    cat.releases(now=1001)  # fresh enough: no second request
    assert len([u for u in session.urls if u.endswith("/branches")]) == 1


def test_catalog_builds_cached_per_head(tmp_path):
    session = ApiSession({})
    cat = BuildsCatalog(str(tmp_path), session=session)
    cat.releases(now=1)
    first = cat.builds("release-2.1.3")
    second = BuildsCatalog(str(tmp_path), session=session).builds("release-2.1.3")
    assert first == second
    assert len([u for u in session.urls if "/git/trees/" in u]) == 1


def test_catalog_offline_keeps_branches(tmp_path):
    BuildsCatalog(str(tmp_path), session=ApiSession({})).releases(now=1)

    class Down(Session):
        def get(self, *a, **k):
            raise OSError("offline")

    rel = BuildsCatalog(str(tmp_path), session=Down({})).releases(refresh=True, now=99999)
    assert rel["error"] == "offline" and len(rel["releases"]) == 5

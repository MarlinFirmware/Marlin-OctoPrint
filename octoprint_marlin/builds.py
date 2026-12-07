# coding=utf-8
"""
MarlinBuilds catalog: prebuilt Marlin firmware for the example configurations.

https://github.com/MarlinFirmware/MarlinBuilds has one branch per Marlin release
(release-2.1.3, release-2.1.2.10, ...). Each holds

  builds/<Vendor>/<Model>[/<Variant>...]/<config file>      Config.h | config.ini | marlin_config.json
  builds/<Vendor>/<Model>[/<Variant>...]/<env>/<name>.zip   one PlatformIO env per folder (2.1.2.10+)
  builds/<Vendor>/<Model>[/<Variant>...]/<name>.zip         no env folder (2.1.2.5 and older)
  .../<stem>.bin.sha256.txt                                 "<config path>\\n<sha256 of the binary>"

The folder holding the config file is the "config". Each zip holds one binary whose file name
matters: SD-card bootloaders look for a specific name (firmware.bin, Robin_nano35.bin, ...) or a
new name each time (firmware-20261126-025431.bin). Repeated builds of a release can leave several
dated zips in one env folder; the newest is used.

There is no index file, but a release branch's whole tree comes from one GitHub API request
(git/trees/<branch>?recursive=1, about 3,700 entries), cached per branch head commit.

No OctoPrint imports here, so it can be tested with plain pytest.
"""

import hashlib
import io
import json
import logging
import os
import re
import tempfile
import time
import zipfile

try:
    from urllib.parse import quote
except ImportError:  # pragma: no cover
    from urllib import quote

REPO = "MarlinFirmware/MarlinBuilds"
API = "https://api.github.com/repos/" + REPO
RAW = "https://raw.githubusercontent.com/" + REPO

CONFIG_MARKERS = ("Config.h", "config.ini", "marlin_config.json")
_STAMP_RE = re.compile(r"(\d{8})[-_](\d{6})")
_BRANCH_RE = re.compile(r"^release-(\d.*)$")


# ~~ Catalog from a git tree


def parse_tree(entries):
    """
    Turn git tree entries ({"path", "type", "size"}) into a list of builds, one per
    (config, env), sorted by config then env:

      {"config": "Creality/Ender-3 V2 Neo/CrealityV422",   # folder under builds/
       "vendor": "Creality", "model": "Ender-3 V2 Neo", "variant": "CrealityV422",
       "env": "STM32F103RC_creality" or None,
       "config_file": "builds/.../Config.h",
       "files": [{"name", "path", "size", "stamp", "sha_path"}, ...]}   # newest first

    Zips not under a config folder (the simulator) are skipped.
    """
    blobs = {e["path"]: e for e in entries if e.get("type") == "blob" and e["path"].startswith("builds/")}
    config_files = {}
    for path in blobs:
        folder, name = path.rsplit("/", 1)
        if name in CONFIG_MARKERS:
            # Prefer the human-readable Config.h if a folder has more than one
            if folder not in config_files or name == "Config.h":
                config_files[folder] = path

    builds = {}
    for path, entry in blobs.items():
        if not path.endswith(".zip"):
            continue
        folder, name = path.rsplit("/", 1)
        if folder in config_files:
            config_dir, env = folder, None
        else:
            parent, _, env = folder.rpartition("/")
            if parent not in config_files:
                continue
            config_dir = parent

        key = (config_dir, env)
        if key not in builds:
            parts = config_dir.split("/")[1:]
            builds[key] = {
                "config": "/".join(parts),
                "vendor": parts[0],
                "model": parts[1] if len(parts) > 1 else parts[0],
                "variant": "/".join(parts[2:]),
                "env": env,
                "config_file": config_files[config_dir],
                "files": [],
            }

        stem = name[:-4]
        sha_path = None
        for candidate in (folder + "/" + stem + ".bin.sha256.txt", folder + "/" + stem + ".hex.sha256.txt"):
            if candidate in blobs:
                sha_path = candidate
                break
        m = _STAMP_RE.search(name)
        builds[key]["files"].append(
            {
                "name": name,
                "path": path,
                "size": entry.get("size"),
                "stamp": m.group(1) + m.group(2) if m else "",
                "sha_path": sha_path,
            }
        )

    result = sorted(builds.values(), key=lambda b: (b["config"].lower(), b["env"] or ""))
    for b in result:
        b["files"].sort(key=lambda f: (f["stamp"], f["name"]), reverse=True)
    return result


def release_of_branch(branch):
    """'release-2.1.3' -> '2.1.3'; None for other branches."""
    m = _BRANCH_RE.match(branch or "")
    return m.group(1) if m else None


# ~~ Configuration files


def parse_config(text, filename):
    """
    Read the options from a Config.h, config.ini or marlin_config.json into {NAME: value}.
    Enabled switches have the value "" (Config.h, json) or "on" (config.ini); both mean enabled.
    """
    options = {}
    if filename.endswith(".json"):
        data = json.loads(text)
        return {str(k).upper(): ("" if v is None else str(v)) for k, v in data.items()}

    if filename.endswith(".ini"):
        section = None
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith(("#", ";")):
                continue
            if line.startswith("["):
                section = line.strip("[]")
                continue
            if section and section.startswith("config:") and "=" in line:
                name, _, value = line.partition("=")
                value = value.strip()
                if value.lower() == "off":
                    continue
                options[name.strip().upper()] = value
        return options

    for line in text.splitlines():
        m = re.match(r"^\s*#define\s+(\w+)(?:\s+(.*?))?\s*(?://.*)?$", line)
        if m:
            options[m.group(1)] = (m.group(2) or "").strip()
    return options


def _unquote(value):
    value = (value or "").strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return value[1:-1]
    return value


def config_summary(options):
    """The options that matter for picking and installing a build."""
    def enabled(name):
        return name in options and options[name].lower() not in ("off", "false", "0")

    return {
        "motherboard": options.get("MOTHERBOARD"),
        "machine_name": _unquote(options.get("CUSTOM_MACHINE_NAME")) or None,
        "serial_port": options.get("SERIAL_PORT"),
        "baudrate": options.get("BAUDRATE"),
        "sdsupport": enabled("SDSUPPORT"),
        "binary_file_transfer": enabled("BINARY_FILE_TRANSFER"),
    }


# ~~ Matching a printer to builds


def _norm(text):
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _tokens(text):
    return set(t for t in re.split(r"[^a-z0-9]+", (text or "").lower()) if t)


def match_score(machine_type, build):
    """
    How well a printer's M115 MACHINE_TYPE (Marlin's CUSTOM_MACHINE_NAME or MACHINE_NAME) fits a
    build's vendor/model folder names, 0..100. Exact model match scores highest.
    """
    m = _norm(machine_type)
    if not m:
        return 0
    model = _norm(build["model"])
    full = _norm(build["vendor"] + build["model"])
    if m in (model, full):
        return 100
    score = 0
    if model and (model in m or m in model):
        # "SOVOL SV03" vs SV-03, "Ender-3 V2" vs "Ender-3 V2 Neo"
        score = 60 + int(30 * min(len(model), len(m)) / max(len(model), len(m)))
    mt = _tokens(machine_type)
    bt = _tokens(build["vendor"] + " " + build["model"] + " " + build["variant"])
    if mt and bt:
        score = max(score, int(60 * len(mt & bt) / len(mt | bt)))
    return score


def match_configs(machine_type, builds, limit=8, threshold=40):
    """Best-matching configs for a MACHINE_TYPE: [{"config", "score"}, ...], best first."""
    best = {}
    for b in builds:
        s = match_score(machine_type, b)
        if s >= threshold and s > best.get(b["config"], 0):
            best[b["config"]] = s
    ranked = sorted(best.items(), key=lambda kv: (-kv[1], kv[0].lower()))
    return [{"config": c, "score": s} for c, s in ranked[:limit]]


# ~~ URLs and download


def raw_url(branch, path):
    return "{}/{}/{}".format(RAW, quote(branch, safe=""), quote(path))


def download_build(session, branch, build_file, dest_dir, timeout=60):
    """
    Download a build zip, extract its one binary into dest_dir and check it against the
    published SHA-256 when there is one. Returns
      {"name", "path", "size", "sha256", "verified": True | False | None}
    (None = no checksum published). Raises IOError on HTTP errors or a checksum mismatch.
    """
    resp = session.get(raw_url(branch, build_file["path"]), timeout=timeout)
    if resp.status_code != 200:
        raise IOError("HTTP {} downloading {}".format(resp.status_code, build_file["name"]))

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        members = [i for i in zf.infolist() if not i.is_dir() and not os.path.basename(i.filename).startswith(".")]
        if len(members) != 1:
            raise IOError("Expected one file in {}, found {}".format(build_file["name"], len(members)))
        info = members[0]
        name = os.path.basename(info.filename)
        data = zf.read(info)

    digest = hashlib.sha256(data).hexdigest()
    verified = None
    if build_file.get("sha_path"):
        sresp = session.get(raw_url(branch, build_file["sha_path"]), timeout=timeout)
        if sresp.status_code == 200:
            published = re.findall(r"\b[0-9a-f]{64}\b", sresp.text)
            if published:
                if digest not in published:
                    raise IOError("Checksum mismatch for {}".format(name))
                verified = True

    if not os.path.isdir(dest_dir):
        os.makedirs(dest_dir)
    path = os.path.join(dest_dir, name)
    fd, tmp = tempfile.mkstemp(dir=dest_dir, suffix=".tmp")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return {"name": name, "path": path, "size": len(data), "sha256": digest, "verified": verified}


# ~~ Cached access to the GitHub API


class BuildsCatalog:
    """
    Release branches and their trees, cached in `folder`:
      branches.json        {"fetched", "branches": {name: head sha}}
      tree-<sha>.json      the parsed builds of one branch head
    """

    def __init__(self, folder, session=None, logger=None, branch_max_age=6 * 3600):
        self.folder = folder
        self._session = session
        self._logger = logger or logging.getLogger(__name__)
        self.branch_max_age = branch_max_age

    @property
    def session(self):
        if self._session is None:
            import requests

            self._session = requests.Session()
            self._session.headers["Accept"] = "application/vnd.github+json"
            self._session.headers["User-Agent"] = "Marlin-OctoPrint"
        return self._session

    def _path(self, name):
        return os.path.join(self.folder, name)

    def _read(self, name):
        try:
            with open(self._path(name)) as f:
                return json.load(f)
        except (IOError, OSError, ValueError):
            return None

    def _write(self, name, data):
        if not os.path.isdir(self.folder):
            os.makedirs(self.folder)
        fd, tmp = tempfile.mkstemp(dir=self.folder, suffix=".tmp")
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        os.replace(tmp, self._path(name))

    def releases(self, refresh=False, now=None):
        """
        {"releases": [{"release": "2.1.3", "branch": "release-2.1.3", "sha": ...}, ...] newest first,
         "fetched": epoch, "error": str or None}
        """
        now = time.time() if now is None else now
        cached = self._read("branches.json") or {"fetched": 0, "branches": {}}
        error = None
        if refresh or not cached["branches"] or now - cached["fetched"] >= self.branch_max_age:
            try:
                resp = self.session.get(API + "/branches", params={"per_page": 100}, timeout=15)
                if resp.status_code != 200:
                    raise IOError("HTTP {}".format(resp.status_code))
                cached = {"fetched": now, "branches": {b["name"]: b["commit"]["sha"] for b in resp.json()}}
                self._write("branches.json", cached)
            except Exception as exc:
                self._logger.warning("Could not list MarlinBuilds branches: %s", exc)
                error = str(exc)

        from_versions = _version_sort_key
        rel = [
            {"release": release_of_branch(name), "branch": name, "sha": sha}
            for name, sha in cached["branches"].items()
            if release_of_branch(name)
        ]
        rel.sort(key=lambda r: from_versions(r["release"]), reverse=True)
        return {"releases": rel, "fetched": cached["fetched"], "error": error}

    def builds(self, branch):
        """Parsed builds of a release branch (fetched once per branch head)."""
        branches = (self._read("branches.json") or {}).get("branches", {})
        sha = branches.get(branch)
        if not sha:
            raise IOError("Unknown MarlinBuilds branch " + branch)
        name = "tree-{}.json".format(sha)
        cached = self._read(name)
        if cached is not None:
            return cached
        resp = self.session.get(API + "/git/trees/" + sha, params={"recursive": 1}, timeout=60)
        if resp.status_code != 200:
            raise IOError("HTTP {} reading the {} tree".format(resp.status_code, branch))
        data = resp.json()
        if data.get("truncated"):
            self._logger.warning("The %s tree listing is truncated; some builds may be missing", branch)
        builds = parse_tree(data.get("tree", []))
        self._write(name, builds)
        # Drop trees of older heads
        for f in os.listdir(self.folder):
            if f.startswith("tree-") and f != name and f[5:-5] not in branches.values():
                try:
                    os.remove(self._path(f))
                except OSError:
                    pass
        return builds

    def config(self, branch, build):
        """Summary of a build's configuration file (fetched on demand, cached by branch head)."""
        sha = ((self._read("branches.json") or {}).get("branches", {})).get(branch, "nosha")
        name = "config-{}-{}.json".format(sha[:12], hashlib.sha1(build["config_file"].encode("utf-8")).hexdigest()[:12])
        cached = self._read(name)
        if cached is not None:
            return cached
        resp = self.session.get(raw_url(branch, build["config_file"]), timeout=30)
        if resp.status_code != 200:
            raise IOError("HTTP {} reading {}".format(resp.status_code, build["config_file"]))
        summary = config_summary(parse_config(resp.text, build["config_file"]))
        self._write(name, summary)
        return summary


def _version_sort_key(text):
    """'2.1.3' > '2.1.3-b3' > '2.1.3-b1' > '2.1.2.10'."""
    base, _, pre = text.partition("-")
    nums = [int(n) for n in re.findall(r"\d+", base)][:4]
    pre_num = [int(n) for n in re.findall(r"\d+", pre)] or [0]
    return tuple(nums) + (0,) * (4 - len(nums)) + ((0, pre_num[0]) if pre else (1, 0))

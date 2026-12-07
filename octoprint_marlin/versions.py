# coding=utf-8
"""
Marlin version parsing and "is there a newer release for this printer" logic.

Pure Python with no OctoPrint imports, so it can be tested with plain pytest on any host.

Version strings this has to understand:

  Release tags       2.1.3  2.1.2.10  2.1 (= 2.1.0)  1.0.2-1 (hotfix of 1.0.2)
  Prerelease tags    2.1.3-b3  1.1.0-RC8
  M115 FIRMWARE_NAME "Marlin <DETAILED_BUILD_VERSION> (<__DATE__> <__TIME__>)", e.g.
                     "Marlin 2.1.2.5 (Nov 19 2024 12:00:00)"
                     "Marlin bugfix-2.1.x (Dec  4 2026 10:11:12)"  development build
                     "Marlin 2.0.8.2-C (...)"                      vendor-modified build
"""

import re
from datetime import date, datetime

__all__ = [
    "Version",
    "parse_version",
    "parse_firmware_name",
    "parse_releases",
    "find_updates",
    "release_info",
    "summarize",
]

_MONTHS = {m: i + 1 for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}

# 2 to 4 numeric parts, then an optional suffix: -b3 / -beta3 / -RC8 / -alpha1 (prerelease) or -1 (hotfix)
_VERSION_RE = re.compile(
    r"^v?(?P<nums>\d+(?:\.\d+){1,3})"
    r"(?:-(?:(?P<pre>alpha|beta|rc|b|a)\.?(?P<pre_num>\d*)|(?P<post>\d+)))?"
    r"(?P<rest>.*)$",
    re.IGNORECASE,
)

# Development branch builds: bugfix-2.1.x, bugfix-2.0.x, 2.0.x, 2.1.x
_DEV_RE = re.compile(r"^(?:bugfix-)?(?P<major>\d+)\.(?P<minor>\d+)\.x\b(?P<rest>.*)$", re.IGNORECASE)

# The build date Marlin appends to M115: "(Nov 19 2024 12:00:00)" (__DATE__ pads the day with a space)
_BUILD_DATE_RE = re.compile(r"\((?P<mon>[A-Z][a-z]{2})\s+(?P<day>\d{1,2})\s+(?P<year>\d{4})(?:\s+[\d:]+)?\)")


class Version:
    """
    A parsed Marlin version.

    kind:
      "release"     a numbered release, maybe a prerelease (prerelease=True)
      "development" a branch build such as bugfix-2.1.x; only `line` (major, minor) is meaningful
    """

    def __init__(self, text, kind, parts=(), prerelease=False, pre_num=0, line=None, vendor_suffix=""):
        self.text = text
        self.kind = kind
        self.parts = tuple(parts)  # always 4 ints for releases
        self.prerelease = prerelease
        self.pre_num = pre_num
        self.line = line  # releases: first three parts; development: (major, minor)
        self.vendor_suffix = vendor_suffix  # trailing text that isn't part of a Marlin version

    @property
    def is_release(self):
        return self.kind == "release"

    @property
    def is_development(self):
        return self.kind == "development"

    def sort_key(self):
        # A prerelease sorts below the release it precedes: 2.1.3-b3 < 2.1.3
        return self.parts + ((0, self.pre_num) if self.prerelease else (1, 0))

    def __lt__(self, other):
        return self.sort_key() < other.sort_key()

    def __eq__(self, other):
        return isinstance(other, Version) and self.kind == other.kind and self.sort_key() == other.sort_key()

    def __hash__(self):
        return hash((self.kind, self.sort_key()))

    def __repr__(self):
        return "Version({!r})".format(self.text)


def parse_version(text):
    """
    Parse a version as written in a tag, M115, or by a user. Returns a Version, or None if the text
    isn't recognizable as a Marlin version.
    """
    if not text:
        return None
    text = text.strip()

    m = _DEV_RE.match(text)
    if m:
        line = (int(m.group("major")), int(m.group("minor")))
        return Version(text, "development", line=line, vendor_suffix=m.group("rest").strip())

    m = _VERSION_RE.match(text)
    if not m:
        return None

    nums = [int(n) for n in m.group("nums").split(".")]
    if m.group("post") is not None:
        if len(nums) > 3:
            return None  # 2.1.2.5-1 isn't a Marlin format
        nums += [0] * (3 - len(nums)) + [int(m.group("post"))]
    nums += [0] * (4 - len(nums))

    prerelease = m.group("pre") is not None
    pre_num = int(m.group("pre_num") or 0) if prerelease else 0

    return Version(
        text,
        "release",
        parts=nums,
        prerelease=prerelease,
        pre_num=pre_num,
        line=tuple(nums[:3]),
        vendor_suffix=m.group("rest").strip(),
    )


def parse_firmware_name(firmware_name, firmware_data=None):
    """
    Interpret the FIRMWARE_NAME from M115 (plus the rest of the parsed M115 data, if available).

    Returns a dict:
      firmware      "marlin" or "other"
      version       the version text ("2.1.2.5", "bugfix-2.1.x"), or None if not recognized
      build_date    ISO date string from the "(Mmm dd yyyy ...)" suffix, or None
      vendor        True if this looks like a vendor-modified Marlin (extra version text, or a
                    SOURCE_CODE_URL other than MarlinFirmware/Marlin)
    """
    firmware_data = firmware_data or {}
    name = (firmware_name or firmware_data.get("FIRMWARE_NAME") or "").strip()

    result = {"firmware": "other", "version": None, "build_date": None, "vendor": False}

    m = re.match(r"^Marlin(?:[\s_-]+|$)(?P<rest>.*)$", name, re.IGNORECASE)
    if not m:
        return result
    result["firmware"] = "marlin"

    rest = m.group("rest")
    dm = _BUILD_DATE_RE.search(rest)
    if dm:
        try:
            result["build_date"] = date(
                int(dm.group("year")), _MONTHS[dm.group("mon")], int(dm.group("day"))
            ).isoformat()
        except (KeyError, ValueError):
            pass
        rest = rest[: dm.start()]
    rest = rest.strip()

    version = parse_version(rest.split()[0]) if rest else None
    if version:
        result["version"] = version.text
        if version.vendor_suffix or len(rest.split()) > 1:
            result["vendor"] = True

    source = firmware_data.get("SOURCE_CODE_URL", "")
    if source and "marlinfirmware/marlin" not in source.lower():
        result["vendor"] = True

    return result


def parse_releases(github_releases):
    """
    Turn GitHub release JSON (list of dicts from /repos/MarlinFirmware/Marlin/releases) into a list
    of release dicts with a parsed "version", sorted newest version first. Drafts and tags that
    don't parse are skipped.
    """
    releases = []
    for r in github_releases:
        if r.get("draft"):
            continue
        v = parse_version(r.get("tag_name"))
        if not v or not v.is_release or v.vendor_suffix:
            continue
        releases.append(
            {
                "tag": r["tag_name"],
                "name": r.get("name") or r["tag_name"],
                "url": r.get("html_url"),
                "published": r.get("published_at"),
                # GitHub's flag isn't reliable (the 2.1.3 betas aren't marked), so trust the tag too
                "prerelease": bool(r.get("prerelease")) or v.prerelease,
                "version": v,
            }
        )
    releases.sort(key=lambda r: r["version"].sort_key(), reverse=True)
    return releases


def release_info(release):
    """A release dict without the Version object, for JSON."""
    if not release:
        return None
    return {k: release[k] for k in ("tag", "name", "url", "published", "prerelease")}


def summarize(record, releases, include_prereleases=False):
    """
    What to show and say about one printer record (see printers.py) given parse_releases() output.

    Returns {"same_line", "newest" (release_info or None), "alert" (bool), "alert_tag" (str or None)}.
    The alert is for the newest release offered, unless the user dismissed that release or a later one.
    """
    result = {"same_line": None, "newest": None, "alert": False, "alert_tag": None}
    if record.get("firmware") != "marlin" or not record.get("version"):
        return result

    updates = find_updates(
        record["version"], releases, include_prereleases=include_prereleases, build_date=record.get("build_date")
    )
    result["same_line"] = release_info(updates["same_line"])
    result["newest"] = release_info(updates["newest"])

    top = updates["newest"] or updates["same_line"]
    if top:
        dismissed = parse_version(record.get("dismissed"))
        if not (dismissed and dismissed.is_release and not dismissed < top["version"]):
            result["alert"] = True
            result["alert_tag"] = top["tag"]
    return result


def _published_date(release):
    try:
        return datetime.strptime(release["published"][:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def find_updates(current, releases, include_prereleases=False, build_date=None):
    """
    Which releases should a printer on `current` (a version string) be told about?

    Returns a dict with:
      same_line   the newest release in the printer's own line (same first three parts:
                  2.1.2.5 -> 2.1.2.10), newer than current. Lowest-risk update, same config format.
      newest      the newest release overall, if newer than current and not already same_line.
                  Usually needs a configuration migration.
      latest      the newest release overall, whether or not it's newer (for display)

    For a development build (bugfix-2.1.x) versions can't be compared by number. Releases are
    reported only when their publish date is after `build_date` (ISO date); with no build date
    nothing is reported as an update.

    Each value is a release dict from parse_releases() or None.
    """
    pool = [r for r in releases if include_prereleases or not r["prerelease"]]
    latest = pool[0] if pool else None
    result = {"same_line": None, "newest": None, "latest": latest}

    cur = parse_version(current) if current else None
    if not cur or not pool:
        return result

    if cur.is_development:
        # A bugfix-M.m.x build follows the newest code of the M.m line, so only the newest release
        # of that line can be newer than it, and only if it was published after the build. Older
        # lines' maintenance releases (2.1.1.9 published after 2.1.3) never are.
        same = [r for r in pool if r["version"].parts[:2] == cur.line]
        built = None
        if build_date:
            try:
                built = datetime.strptime(build_date[:10], "%Y-%m-%d").date()
            except ValueError:
                pass
        if same and built and (_published_date(same[0]) or date.min) > built:
            result["same_line"] = same[0]
        # A release of a newer line (bugfix-2.0.x -> 2.1.3) is newer whatever the dates.
        if latest["version"].parts[:2] > cur.line:
            result["newest"] = latest
        return result

    newer = [r for r in pool if cur < r["version"]]
    same = [r for r in newer if r["version"].line == cur.line]
    result["same_line"] = same[0] if same else None
    if newer and newer[0] is not result["same_line"]:
        result["newest"] = newer[0]
    return result

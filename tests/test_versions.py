"""Version parsing and update selection (pure Python; runs with plain pytest)."""

import pytest

from versions import find_updates, parse_firmware_name, parse_releases, parse_version

# ~~ parse_version


@pytest.mark.parametrize(
    "text, parts, pre",
    [
        ("2.1.3", (2, 1, 3, 0), False),
        ("2.1.2.10", (2, 1, 2, 10), False),
        ("2.1", (2, 1, 0, 0), False),
        ("1.0.2-1", (1, 0, 2, 1), False),  # hotfix, not a prerelease
        ("2.1.3-b3", (2, 1, 3, 0), True),
        ("1.1.0-RC8", (1, 1, 0, 0), True),
        ("v2.0.9.3", (2, 0, 9, 3), False),
    ],
)
def test_parse_release_versions(text, parts, pre):
    v = parse_version(text)
    assert v.is_release
    assert v.parts == parts
    assert v.prerelease is pre
    assert v.vendor_suffix == ""


@pytest.mark.parametrize("text, line", [("bugfix-2.1.x", (2, 1)), ("bugfix-2.0.x", (2, 0)), ("2.0.x", (2, 0))])
def test_parse_development_versions(text, line):
    v = parse_version(text)
    assert v.is_development
    assert v.line == line


@pytest.mark.parametrize("text", ["", None, "Ender", "V1", "2.1.2.5-1"])
def test_parse_garbage(text):
    assert parse_version(text) is None


def test_version_order():
    order = ["1.1.0-RC8", "1.1.0", "2.0.9.13", "2.1", "2.1.2.5", "2.1.2.10", "2.1.3-b1", "2.1.3-b3", "2.1.3"]
    versions = [parse_version(t) for t in order]
    assert sorted(reversed(versions)) == versions


def test_vendor_suffix():
    assert parse_version("2.0.8.2-C").vendor_suffix == "-C"  # not a known suffix form
    assert parse_version("2.1.2.1_Ender").vendor_suffix == "_Ender"


# ~~ parse_firmware_name (M115)


def test_m115_release():
    info = parse_firmware_name(
        "Marlin 2.1.2.5 (Nov 19 2024 12:00:00)", {"SOURCE_CODE_URL": "github.com/MarlinFirmware/Marlin"}
    )
    assert info == {"firmware": "marlin", "version": "2.1.2.5", "build_date": "2024-11-19", "vendor": False}


def test_m115_development_build_padded_day():
    info = parse_firmware_name("Marlin bugfix-2.1.x (Dec  4 2026 10:11:12)")
    assert info["version"] == "bugfix-2.1.x"
    assert info["build_date"] == "2026-12-04"
    assert info["vendor"] is False


def test_m115_vendor_source_url():
    info = parse_firmware_name("Marlin 2.0.8.2 (Jul 13 2022 10:00:00)", {"SOURCE_CODE_URL": "github.com/CrealityOfficial/Ender-3_S1"})
    assert info["version"] == "2.0.8.2"
    assert info["vendor"] is True


def test_m115_vendor_extra_text():
    info = parse_firmware_name("Marlin 2.0.1 Ender-3 V2")
    assert info["version"] == "2.0.1"
    assert info["vendor"] is True


def test_m115_marlin_no_version():
    info = parse_firmware_name("Marlin")
    assert info["firmware"] == "marlin"
    assert info["version"] is None


@pytest.mark.parametrize("name", ["Klipper", "Prusa-Firmware 3.14.1", "RepRapFirmware for Duet 3", "Virtual Marlin 1.0"])
def test_m115_not_marlin(name):
    assert parse_firmware_name(name)["firmware"] == "other"


def test_m115_name_from_data():
    assert parse_firmware_name(None, {"FIRMWARE_NAME": "Marlin 2.1.3"})["version"] == "2.1.3"


# ~~ parse_releases


def test_parse_releases_sorted_by_version_not_date(github_releases):
    releases = parse_releases(github_releases)
    tags = [r["tag"] for r in releases]
    assert tags[0] == "2.1.3"
    # 2.1.1.9 was published after 2.1.3 but is an older version
    assert tags.index("2.1.3") < tags.index("2.1.2.10") < tags.index("2.1.1.9")


def test_betas_are_prereleases_even_if_github_says_no(github_releases):
    beta = next(r for r in parse_releases(github_releases) if r["tag"] == "2.1.3-b3")
    assert beta["prerelease"] is True


def test_drafts_skipped():
    rel = parse_releases(
        [
            {"tag_name": "2.2.0", "draft": True},
            {"tag_name": "2.1.3", "draft": False, "html_url": "u", "published_at": "2026-11-26T11:07:34Z"},
            {"tag_name": "nonsense"},
        ]
    )
    assert [r["tag"] for r in rel] == ["2.1.3"]


# ~~ find_updates


def tags(result):
    return {k: (v["tag"] if v else None) for k, v in result.items()}


@pytest.mark.parametrize(
    "current, same_line, newest",
    [
        ("2.1.2.5", "2.1.2.10", "2.1.3"),  # maintenance update and a newer line
        ("2.1.2.10", None, "2.1.3"),  # newest of its line already
        ("2.1.3", None, None),  # up to date
        ("2.1.3-b3", "2.1.3", None),  # beta -> final, in the same line
        ("2.0.9.3", "2.0.9.13", "2.1.3"),
        ("2.1", "2.1.0.7", "2.1.3"),
        ("1.1.9", "1.1.9.2", "2.1.3"),
        ("2.2.0", None, None),  # newer than anything released
    ],
)
def test_find_updates_releases(github_releases, current, same_line, newest):
    result = tags(find_updates(current, parse_releases(github_releases)))
    assert result["same_line"] == same_line
    assert result["newest"] == newest
    assert result["latest"] == "2.1.3"


def test_find_updates_prereleases_opt_in(github_releases):
    releases = parse_releases(github_releases)
    assert tags(find_updates("2.1.3-b1", releases))["same_line"] == "2.1.3"
    # A final release always beats the betas before it, so 2.1.3 still wins with prereleases on
    assert tags(find_updates("2.1.3-b1", releases, include_prereleases=True))["same_line"] == "2.1.3"
    # Without the final release, a later beta is offered only when prereleases are wanted
    no_final = [r for r in releases if r["tag"] != "2.1.3"]
    assert tags(find_updates("2.1.3-b1", no_final))["same_line"] is None
    assert tags(find_updates("2.1.3-b1", no_final, include_prereleases=True))["same_line"] == "2.1.3-b3"


@pytest.mark.parametrize(
    "current, build_date, same_line, newest",
    [
        ("bugfix-2.1.x", "2026-11-01", "2.1.3", None),  # 2.1.3 came out Nov 26, after this build
        ("bugfix-2.1.x", "2026-12-04", None, None),  # built after 2.1.3: nothing newer (2.1.1.9 is older code)
        ("bugfix-2.1.x", None, None, None),  # no build date: can't tell
        ("bugfix-2.0.x", None, None, "2.1.3"),  # a newer line is newer regardless of dates
        ("bugfix-2.0.x", "2026-12-04", None, "2.1.3"),
    ],
)
def test_find_updates_development(github_releases, current, build_date, same_line, newest):
    result = tags(find_updates(current, parse_releases(github_releases), build_date=build_date))
    assert result["same_line"] == same_line
    assert result["newest"] == newest


def test_find_updates_unknown_version(github_releases):
    result = tags(find_updates("Ender", parse_releases(github_releases)))
    assert result == {"same_line": None, "newest": None, "latest": "2.1.3"}


def test_find_updates_no_releases():
    assert find_updates("2.1.2.5", []) == {"same_line": None, "newest": None, "latest": None}

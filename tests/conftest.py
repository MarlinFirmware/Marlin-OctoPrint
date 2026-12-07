"""
Make the plugin's pure-Python modules (versions.py, releases.py) importable as top-level modules,
so their tests run with plain pytest on any host, without OctoPrint installed. Importing them as
octoprint_marlin.versions would first run octoprint_marlin/__init__.py, which needs OctoPrint.
"""

import json
import os
import sys

import pytest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "octoprint_marlin"))


@pytest.fixture
def github_releases():
    """MarlinFirmware/Marlin releases as returned by the GitHub API (recorded 2026-12-06, 106 releases)."""
    with open(os.path.join(HERE, "fixtures", "releases.json")) as f:
        return json.load(f)

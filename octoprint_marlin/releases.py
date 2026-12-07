# coding=utf-8
"""
Fetch and cache the list of Marlin releases from GitHub.

The unauthenticated GitHub API allows 60 requests an hour per IP address, shared with everything
else on the network, so requests are conditional (ETag; a 304 doesn't count against the limit) and
the result is cached on disk. A failed fetch keeps the cached list, so the plugin works offline.

No OctoPrint imports here, so it can be tested with plain pytest.
"""

import json
import logging
import os
import tempfile
import time

RELEASES_URL = "https://api.github.com/repos/MarlinFirmware/Marlin/releases"
PER_PAGE = 100
MAX_PAGES = 3  # 106 releases at the end of 2026

# Only these fields are kept, to keep the cache small
FIELDS = ("tag_name", "name", "prerelease", "draft", "published_at", "html_url")


class ReleaseCache:
    """
    Releases cached in a JSON file:
      {"etag": ..., "fetched": <epoch secs of last successful check>, "releases": [...], "error": ...}
    """

    def __init__(self, path, session=None, logger=None):
        self.path = path
        self._session = session
        self._logger = logger or logging.getLogger(__name__)
        self.data = {"etag": None, "fetched": 0, "releases": [], "error": None}
        self._load()

    @property
    def session(self):
        if self._session is None:
            import requests  # OctoPrint depends on requests; imported late so tests can run without it

            self._session = requests.Session()
            self._session.headers["Accept"] = "application/vnd.github+json"
            self._session.headers["User-Agent"] = "OctoPrint-Marlin"
        return self._session

    @property
    def releases(self):
        return self.data["releases"]

    @property
    def fetched(self):
        return self.data["fetched"]

    @property
    def error(self):
        return self.data.get("error")

    def is_stale(self, max_age_secs, now=None):
        if not self.fetched:
            return True
        now = time.time() if now is None else now
        return (now - self.fetched) >= max_age_secs

    def refresh(self, now=None):
        """
        Fetch the release list if it changed. Returns True if the list changed.
        Never raises for network/HTTP errors: they are logged and kept in data["error"].
        """
        now = time.time() if now is None else now
        try:
            changed = self._fetch()
            self.data["fetched"] = now
            self.data["error"] = None
        except Exception as exc:  # network down, rate limited, bad JSON...
            self._logger.warning("Could not fetch Marlin releases: %s", exc)
            self.data["error"] = str(exc)
            changed = False
        self._save()
        return changed

    def _fetch(self):
        headers = {}
        if self.data.get("etag") and self.releases:
            headers["If-None-Match"] = self.data["etag"]

        resp = self.session.get(RELEASES_URL, params={"per_page": PER_PAGE}, headers=headers, timeout=15)
        if resp.status_code == 304:
            return False
        self._check(resp)

        etag = resp.headers.get("ETag")
        releases = list(resp.json())
        # Follow pagination; the first page's ETag is enough to detect a change next time
        page = 1
        while page < MAX_PAGES and len(resp.json()) == PER_PAGE:
            page += 1
            resp = self.session.get(RELEASES_URL, params={"per_page": PER_PAGE, "page": page}, timeout=15)
            self._check(resp)
            releases += list(resp.json())

        releases = [{k: r.get(k) for k in FIELDS} for r in releases]
        changed = releases != self.releases
        self.data["etag"] = etag
        self.data["releases"] = releases
        return changed

    @staticmethod
    def _check(resp):
        if resp.status_code != 200:
            msg = "HTTP {}".format(resp.status_code)
            if resp.status_code == 403 and resp.headers.get("X-RateLimit-Remaining") == "0":
                msg += " (GitHub rate limit reached)"
            raise IOError(msg)

    def _load(self):
        try:
            with open(self.path) as f:
                data = json.load(f)
            if isinstance(data.get("releases"), list):
                self.data.update(data)
        except (IOError, OSError, ValueError):
            pass

    def _save(self):
        folder = os.path.dirname(self.path) or "."
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(self.data, f)
            os.replace(tmp, self.path)
        except Exception:
            self._logger.exception("Could not save the release cache to %s", self.path)
            try:
                os.remove(tmp)
            except OSError:
                pass

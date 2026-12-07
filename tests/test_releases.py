"""ReleaseCache: conditional GitHub fetches, pagination, offline behaviour (no network used)."""

import json

from releases import ReleaseCache


class FakeResponse:
    def __init__(self, status, body=None, headers=None):
        self.status_code = status
        self._body = body
        self.headers = headers or {}

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"params": params, "headers": headers or {}})
        resp = self.responses.pop(0)
        if isinstance(resp, Exception):
            raise resp
        return resp


def rel(tag):
    return {"tag_name": tag, "name": "Marlin " + tag, "draft": False, "prerelease": False,
            "published_at": "2026-11-26T11:07:34Z", "html_url": "https://x/" + tag, "body": "long notes"}


def test_fetch_saves_and_strips_fields(tmp_path):
    path = str(tmp_path / "releases.json")
    session = FakeSession([FakeResponse(200, [rel("2.1.3")], {"ETag": '"abc"'})])
    cache = ReleaseCache(path, session=session)
    assert cache.refresh(now=1000) is True
    assert cache.releases[0]["tag_name"] == "2.1.3"
    assert "body" not in cache.releases[0]
    saved = json.load(open(path))
    assert saved["etag"] == '"abc"' and saved["fetched"] == 1000 and saved["error"] is None


def test_conditional_request_304(tmp_path):
    path = str(tmp_path / "releases.json")
    ReleaseCache(path, session=FakeSession([FakeResponse(200, [rel("2.1.3")], {"ETag": '"abc"'})])).refresh(now=1)

    session = FakeSession([FakeResponse(304)])
    cache = ReleaseCache(path, session=session)  # reloads from disk
    assert cache.refresh(now=2) is False
    assert session.calls[0]["headers"]["If-None-Match"] == '"abc"'
    assert cache.fetched == 2
    assert cache.releases[0]["tag_name"] == "2.1.3"


def test_pagination(tmp_path):
    page1 = [rel("1.0.{}".format(i)) for i in range(100)]
    session = FakeSession([FakeResponse(200, page1, {"ETag": "e"}), FakeResponse(200, [rel("0.9")])])
    cache = ReleaseCache(str(tmp_path / "r.json"), session=session)
    cache.refresh()
    assert len(cache.releases) == 101
    assert session.calls[1]["params"]["page"] == 2


def test_offline_keeps_cache(tmp_path):
    path = str(tmp_path / "releases.json")
    ReleaseCache(path, session=FakeSession([FakeResponse(200, [rel("2.1.3")], {"ETag": "e"})])).refresh(now=1)

    cache = ReleaseCache(path, session=FakeSession([OSError("network is unreachable")]))
    assert cache.refresh(now=5) is False
    assert cache.releases[0]["tag_name"] == "2.1.3"
    assert cache.fetched == 1  # a failed check doesn't count as checked
    assert "unreachable" in cache.error


def test_rate_limited(tmp_path):
    session = FakeSession([FakeResponse(403, {}, {"X-RateLimit-Remaining": "0"})])
    cache = ReleaseCache(str(tmp_path / "r.json"), session=session)
    cache.refresh()
    assert "rate limit" in cache.error


def test_stale(tmp_path):
    cache = ReleaseCache(str(tmp_path / "r.json"), session=FakeSession([]))
    assert cache.is_stale(3600, now=10)  # never fetched
    cache.data["fetched"] = 10
    assert not cache.is_stale(3600, now=3000)
    assert cache.is_stale(3600, now=3610)


def test_corrupt_cache_file(tmp_path):
    path = tmp_path / "r.json"
    path.write_text("{not json")
    assert ReleaseCache(str(path), session=FakeSession([])).releases == []

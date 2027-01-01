"""Tests for the shared MusicBrainz door — the User-Agent, the retry gaps
and the warn lines. urllib is monkeypatched; no network."""

import json
from io import StringIO
from urllib.error import HTTPError

from skive import musicbrainz as mb

MBID = "07e0f4a5-2c8e-4f5d-9a1b-3c4d5e6f7a8b"
URL = f"https://musicbrainz.org/ws/2/release/{MBID}?inc=release-groups&fmt=json"


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def read(self):
        return self.body.encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_urlopen(responses, seen=None):
    def urlopen(request, timeout=None):
        if seen is not None:
            seen["ua"] = request.get_header("User-agent")
        result = responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return FakeResponse(json.dumps(result))

    return urlopen


def test_user_agent_uses_the_contact_email(monkeypatch):
    monkeypatch.setenv("MB_CONTACT_EMAIL", "ops@example.com")
    assert mb.user_agent() == "skive/0.1.0 (ops@example.com)"


def test_user_agent_falls_back_to_the_repo_url(monkeypatch):
    monkeypatch.delenv("MB_CONTACT_EMAIL", raising=False)
    assert mb.user_agent() == "skive/0.1.0 (https://github.com/OpalBolt/cd-rip-stack)"


def test_get_json_reads_the_contact_at_call_time(monkeypatch):
    monkeypatch.delenv("MB_CONTACT_EMAIL", raising=False)
    seen = []

    def urlopen(request, timeout=None):
        seen.append(request.get_header("User-agent"))
        return FakeResponse("{}")

    monkeypatch.setattr(mb.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(mb.time, "sleep", lambda seconds: None)

    mb.get_json(URL)
    monkeypatch.setenv("MB_CONTACT_EMAIL", "late@example.com")
    mb.get_json(URL)

    assert seen == [
        "skive/0.1.0 (https://github.com/OpalBolt/cd-rip-stack)",
        "skive/0.1.0 (late@example.com)",
    ]


def test_get_json_retries_with_the_gap_sequence(monkeypatch):
    """Load-shaped failures retry across all four requests, gaps 5/15/30."""
    responses = [OSError("down")] * 4
    sleeps = []
    monkeypatch.setattr(mb.urllib.request, "urlopen", fake_urlopen(responses))
    monkeypatch.setattr(mb.time, "sleep", sleeps.append)

    assert mb.get_json(URL) is None
    assert sleeps == [5, 15, 30]


def test_get_json_recovers_within_the_budget(monkeypatch):
    responses = [OSError("down"), OSError("down"), {"release-group": {"id": MBID}}]
    sleeps = []
    monkeypatch.setattr(mb.urllib.request, "urlopen", fake_urlopen(responses))
    monkeypatch.setattr(mb.time, "sleep", sleeps.append)

    doc = mb.get_json(URL)

    assert doc == {"release-group": {"id": MBID}}
    assert sleeps == [5, 15]


def test_get_json_warns_per_retry_with_the_decoded_header(monkeypatch, capsys):
    hdrs = {"X-RateLimit-Who": "global"}
    responses = [
        HTTPError(URL, 503, "Service Unavailable", hdrs, None),
        {"release-group": {"id": MBID}},
    ]
    monkeypatch.setattr(mb.urllib.request, "urlopen", fake_urlopen(responses))
    monkeypatch.setattr(mb.time, "sleep", lambda seconds: None)

    mb.get_json(URL)

    assert "musicbrainz 503 (global rate limit) — retry 1/4 in 5 s" in capsys.readouterr().err


def test_get_json_decodes_the_search_shed_header(monkeypatch, capsys):
    hdrs = {"X-RateLimit-Who": "search-shed"}
    responses = [
        HTTPError(URL, 503, "Service Unavailable", hdrs, None),
        {"release-group": {"id": MBID}},
    ]
    monkeypatch.setattr(mb.urllib.request, "urlopen", fake_urlopen(responses))
    monkeypatch.setattr(mb.time, "sleep", lambda seconds: None)

    mb.get_json(URL)

    assert "musicbrainz 503 (search-shed rate limit) — retry 1/4 in 5 s" in (
        capsys.readouterr().err
    )


def test_get_json_warns_without_the_header(monkeypatch, capsys):
    responses = [
        HTTPError(URL, 503, "Service Unavailable", None, None),
        {"release-group": {"id": MBID}},
    ]
    monkeypatch.setattr(mb.urllib.request, "urlopen", fake_urlopen(responses))
    monkeypatch.setattr(mb.time, "sleep", lambda seconds: None)

    mb.get_json(URL)

    assert "musicbrainz 503 — retry 1/4 in 5 s" in capsys.readouterr().err


def test_get_json_exhaustion_returns_none(monkeypatch):
    responses = [OSError("down")] * 4
    calls = []

    def counting(request, timeout=None):
        calls.append(request.full_url)
        responses.pop(0)
        raise OSError("down")

    monkeypatch.setattr(mb.urllib.request, "urlopen", counting)
    monkeypatch.setattr(mb.time, "sleep", lambda seconds: None)

    assert mb.get_json(URL) is None
    assert len(calls) == 4


def test_get_json_client_error_fails_fast(monkeypatch):
    calls = []

    def not_found(request, timeout=None):
        calls.append(request.full_url)
        raise HTTPError(URL, 404, "Not Found", None, None)

    sleeps = []
    monkeypatch.setattr(mb.urllib.request, "urlopen", not_found)
    monkeypatch.setattr(mb.time, "sleep", sleeps.append)

    assert mb.get_json(URL) is None
    assert len(calls) == 1
    assert sleeps == []


def test_get_json_malformed_200_exhausts_to_none(monkeypatch):
    monkeypatch.setattr(
        mb.urllib.request, "urlopen", lambda request, timeout=None: StringIO("not json")
    )
    monkeypatch.setattr(mb.time, "sleep", lambda seconds: None)

    assert mb.get_json(URL) is None

"""The one MusicBrainz HTTP door — stdlib only, shared by every ws/2 lookup.

It builds the User-Agent (MusicBrainz throttles anonymous clients; skive
identifies itself with a version and a contact), retries the load-shaped
failures (5xx, network errors) with growing gaps, fails fast on 4xx (the
query's fault, retrying cannot fix it), and emits one warn event line per
retry so the run log shows the pacing. Any exhaustion resolves to None —
the caller keeps its no-lookup outcome, never an error.
"""

import json
import os
import time
import urllib.error
import urllib.request

import skive
from skive import ui

_REPO_URL = "https://github.com/OpalBolt/cd-rip-stack"
_ATTEMPTS = 4
_GAPS = (5, 15, 30)


def user_agent() -> str:
    """`skive/<version> (<contact>)`, built per call so a late
    MB_CONTACT_EMAIL still applies; the repo URL stands in for a contact."""
    contact = os.environ.get("MB_CONTACT_EMAIL") or _REPO_URL
    return f"skive/{skive.__version__} ({contact})"


def _retry_line(head: str, who: str | None, retry: int, gap: int) -> None:
    """One warn event line per retry, decoding the rate-limit header."""
    paren = f" ({who} rate limit)" if who else ""
    ui.warn(f"musicbrainz {head}{paren} — retry {retry}/{_ATTEMPTS} in {gap} s")


def get_json(url: str, timeout: int = 10) -> dict | None:
    """One GET as skive, retried across _ATTEMPTS requests with the _GAPS
    pacing; the parsed JSON dict, or None on 4xx or exhaustion."""
    for attempt in range(_ATTEMPTS):
        if attempt:
            time.sleep(_GAPS[attempt - 1])
        request = urllib.request.Request(url, headers={"User-Agent": user_agent()})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as err:
            if 400 <= err.code < 500:
                return None
            if attempt + 1 < _ATTEMPTS:
                who = err.headers.get("X-RateLimit-Who") if err.headers else None
                _retry_line(str(err.code), who, attempt + 1, _GAPS[attempt])
        except Exception:  # noqa: BLE001 — network/JSON/OS failure retries like load
            if attempt + 1 < _ATTEMPTS:
                _retry_line("network error", None, attempt + 1, _GAPS[attempt])
    return None

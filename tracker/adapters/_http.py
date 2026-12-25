"""HTTP session with retries for the public reads (RPCs and APIs without a key)."""
from __future__ import annotations

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

TIMEOUT = 15  # seconds per attempt


def session_with_retries(retries: int = 2, wait: float = 1.0) -> requests.Session:
    """Retries network failures and 429 and 5xx answers.

    Only for reads: repeating them changes nothing. Not used with Kraken, which signs every request.
    The Retry-After header is ignored so the wait has a ceiling (a public RPC can ask for hours).
    """
    policy = Retry(total=retries, backoff_factor=wait, status_forcelist=(429, 500, 502, 503, 504),
                   allowed_methods=None, raise_on_status=False, respect_retry_after_header=False)
    adapter = HTTPAdapter(max_retries=policy)
    session = requests.Session()
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def brief(error: Exception, length: int = 140) -> str:
    """The error on one short line: network errors carry the whole URL and the trace, too long for a warning."""
    text = " ".join(str(error).split()) or type(error).__name__
    return text if len(text) <= length else text[: length - 1] + "…"

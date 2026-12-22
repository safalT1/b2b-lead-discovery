"""HTTP helpers shared by discovery providers: timeouts, retries and readable errors.

Public Overpass/Wikidata servers answer with 429/502/504, drop connections, or
return an HTML error page with HTTP 200. Every provider call goes through
:func:`request` so these cases are retried with backoff and reported in a way a
user can understand.
"""

from __future__ import annotations

import logging
import random
import re
import time

import httpx

log = logging.getLogger(__name__)

# Status codes worth another try: rate limits and gateway/server hiccups.
TRANSIENT_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})
_MAX_BACKOFF = 8.0


def backoff_delay(attempt: int, response: httpx.Response | None = None) -> float:
    """Exponential delay with jitter, honouring a small Retry-After header."""
    if response is not None:
        retry_after = (response.headers.get("retry-after") or "").strip()
        if retry_after.isdigit():
            return min(max(float(retry_after), 0.5), 10.0)
    return min(1.5 * (2 ** attempt), _MAX_BACKOFF) + random.uniform(0, 0.4)


def request(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    attempts: int = 3,
    **kwargs,
) -> httpx.Response:
    """Send a request, retrying timeouts, connection errors and transient statuses.

    Returns the last response (the caller decides whether it is usable) and
    raises the last transport error if every attempt failed.
    """
    last_error: httpx.TransportError | None = None
    for attempt in range(max(attempts, 1)):
        try:
            response = client.request(method, url, **kwargs)
        except httpx.TransportError as exc:
            last_error = exc
            if attempt + 1 >= attempts:
                raise
            delay = backoff_delay(attempt)
            log.info("%s %s failed (%s), retrying in %.1fs", method, url, type(exc).__name__, delay)
            time.sleep(delay)
            continue
        if response.status_code in TRANSIENT_STATUS and attempt + 1 < attempts:
            delay = backoff_delay(attempt, response)
            log.info("%s %s -> HTTP %s, retrying in %.1fs", method, url, response.status_code, delay)
            time.sleep(delay)
            continue
        return response
    raise last_error or RuntimeError("request failed")  # pragma: no cover


def json_body(response: httpx.Response) -> dict | None:
    """Return the parsed JSON object, or None when the body is not JSON.

    Overpass servers sometimes answer HTTP 200 with an HTML error page, so the
    status code alone cannot tell us whether the call worked.
    """
    try:
        data = response.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def error_text(response: httpx.Response, limit: int = 160) -> str:
    """Short, human-readable reason taken from an error response."""
    body = " ".join((response.text or "").split())
    match = re.search(r"<strong[^>]*>Error</strong>\s*:?\s*(.*?)</p>", body, re.I | re.S)
    if match:
        body = " ".join(match.group(1).split())
    if not body:
        return f"HTTP {response.status_code}"
    return body[:limit]


def describe_exception(exc: BaseException) -> str:
    """Plain-words reason for a failed request."""
    if isinstance(exc, httpx.ConnectTimeout):
        return "connection timed out"
    if isinstance(exc, httpx.ReadTimeout):
        return "server did not answer in time"
    if isinstance(exc, httpx.WriteTimeout):
        return "upload timed out"
    if isinstance(exc, httpx.ConnectError):
        return "could not connect (DNS or network problem)"
    if isinstance(exc, httpx.RemoteProtocolError):
        return "server closed the connection"
    if isinstance(exc, httpx.TransportError):
        return f"network error ({type(exc).__name__})"
    return f"{type(exc).__name__}: {exc}"[:120]

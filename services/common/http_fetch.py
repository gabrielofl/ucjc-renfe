"""Bounded JSON retrieval with retryable-error classification and full jitter."""

from __future__ import annotations

import json
import random
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import certifi


def _verified_ssl_context():
    """Use the platform trust store, with certifi for Python installs lacking one."""
    context = ssl.create_default_context()
    paths = ssl.get_default_verify_paths()
    if not paths.cafile and not paths.capath:
        context.load_verify_locations(cafile=certifi.where())
    return context


SSL_CONTEXT = _verified_ssl_context()


class FetchError(RuntimeError):
    def __init__(self, message: str, metadata: dict):
        super().__init__(message)
        self.metadata = metadata


def _retry_after_seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            target = parsedate_to_datetime(value)
            if target.tzinfo is None:
                target = target.replace(tzinfo=timezone.utc)
            return max(0.0, (target - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None


def fetch_bytes(
    url: str,
    *,
    accept: str = "application/json",
    timeout: float = 25,
    max_attempts: int = 5,
    base_delay: float = 1,
    max_delay: float = 30,
) -> tuple[bytes, dict]:
    """Fetch response bytes with bounded retries and capped full jitter."""
    started = time.monotonic()
    last_error = ""
    last_status = None
    last_retry_after = None
    attempts = 0
    for attempt in range(max_attempts):
        attempts = attempt + 1
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": "RailControlAcademicPrototype/0.1",
                "Accept": accept,
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout, context=SSL_CONTEXT) as response:
                body = response.read()
                status = getattr(response, "status", 200)
            latency_ms = round((time.monotonic() - started) * 1000, 1)
            return body, {
                "http_status": status,
                "latency_ms": latency_ms,
                "attempts": attempts,
                "retry_after_seconds": None,
            }
        except urllib.error.HTTPError as exc:
            last_status = exc.code
            last_error = f"HTTP {exc.code}: {exc.reason}"
            last_retry_after = _retry_after_seconds(exc.headers.get("Retry-After"))
            retryable = exc.code in (408, 429) or 500 <= exc.code <= 599
            if not retryable:
                break
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            last_status = None
            last_error = f"{type(exc).__name__}: {exc}"
            last_retry_after = None
        if attempt + 1 >= max_attempts:
            break
        ceiling = min(max_delay, base_delay * (2**attempt))
        if last_status == 429 and last_retry_after is not None:
            # Do not retry earlier than the service asks. If that exceeds this
            # startup's bounded wait, return control to the caller for next run.
            if last_retry_after > max_delay:
                break
            delay = last_retry_after
        else:
            delay = random.uniform(0, ceiling)
        time.sleep(delay)

    metadata = {
        "http_status": last_status,
        "latency_ms": round((time.monotonic() - started) * 1000, 1),
        "attempts": attempts,
        "retry_after_seconds": last_retry_after,
    }
    raise FetchError(last_error or "No se pudo obtener el origen", metadata)


def fetch_json(
    url: str,
    *,
    accept: str = "application/json",
    timeout: float = 25,
    max_attempts: int = 5,
    base_delay: float = 1,
    max_delay: float = 30,
) -> tuple[dict | list, dict]:
    """Fetch and decode JSON; malformed successful responses are not retried."""
    body, metadata = fetch_bytes(
        url,
        accept=accept,
        timeout=timeout,
        max_attempts=max_attempts,
        base_delay=base_delay,
        max_delay=max_delay,
    )
    try:
        return json.loads(body), metadata
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FetchError(f"Respuesta JSON inválida: {exc}", metadata) from exc

"""Resilient HTTP transport with urllib->curl TLS fallback and host circuit breaker.

Inspired by battle-tested public market-data proxy patterns:
- Realistic browser User-Agent / Referer headers for public quote portals.
- Automatic fallback to system ``curl`` when Python's TLS fingerprint triggers
  upstream resets (common on Eastmoney / Sina public endpoints).
- Process-local bounded exponential circuit breaker so persistently failing or
  rate-limited upstreams fast-fail instead of stalling refresh/brief pipelines.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from threading import Lock
import time
from typing import Any, Callable
from urllib.request import Request, urlopen


DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36"
)

_CURL_EXECUTABLE = shutil.which("curl.exe") or shutil.which("curl")


class ResilientHttpError(RuntimeError):
    """Raised when both urllib and curl fail or a circuit is currently open."""


class CircuitBreaker:
    """Thread-safe exponential-backoff circuit breaker keyed by provider/endpoint."""

    _BACKOFF_SECONDS = (60.0, 180.0, 600.0)

    def __init__(self, *, now: Callable[[], float] = time.monotonic) -> None:
        self._now = now
        self._lock = Lock()
        self._state: dict[str, tuple[int, float]] = {}  # key -> (fail_count, open_until)

    def is_open(self, key: str) -> bool:
        with self._lock:
            entry = self._state.get(key)
            if entry is None:
                return False
            _count, open_until = entry
            return self._now() < open_until

    def record_success(self, key: str) -> None:
        with self._lock:
            self._state.pop(key, None)

    def record_failure(self, key: str, *, cooldown_seconds: float | None = None) -> float:
        with self._lock:
            prev_count, _ = self._state.get(key, (0, 0.0))
            next_count = prev_count + 1
            if cooldown_seconds is not None:
                delay = float(cooldown_seconds)
            else:
                idx = min(next_count - 1, len(self._BACKOFF_SECONDS) - 1)
                delay = self._BACKOFF_SECONDS[idx]
            self._state[key] = (next_count, self._now() + delay)
            return delay

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._state.clear()
            else:
                self._state.pop(key, None)


# Shared process-local breaker for known flaky or permission-gated endpoints.
DEFAULT_CIRCUIT_BREAKER = CircuitBreaker()


def _curl_fetch_bytes(
    url: str,
    *,
    headers: dict[str, str],
    timeout: float,
    curl_executable: str | None = _CURL_EXECUTABLE,
) -> bytes:
    if not curl_executable:
        raise ResilientHttpError("curl executable unavailable")
    timeout_sec = max(1, int(round(timeout)))
    args = [curl_executable, "-sS", "-f", "--max-time", str(timeout_sec)]
    for key, value in headers.items():
        args.extend(["-H", f"{key}: {value}"])
    args.append(url)
    completed = subprocess.run(
        args,
        capture_output=True,
        timeout=timeout + 3.0,
        check=False,
    )
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", errors="replace").strip()[:160]
        raise ResilientHttpError(f"curl({completed.returncode}) failed: {detail}")
    return completed.stdout


def fetch_text_resilient(
    url: str,
    *,
    referer: str | None = None,
    headers: dict[str, str] | None = None,
    encoding: str = "utf-8",
    timeout: float = 8.0,
    retries: int = 0,
    circuit_key: str | None = None,
    circuit_breaker: CircuitBreaker | None = None,
    opener: Callable[..., Any] = urlopen,
    allow_curl_fallback: bool = True,
) -> str:
    """Fetch text using urllib with optional curl fallback and circuit breaker."""

    breaker = circuit_breaker or DEFAULT_CIRCUIT_BREAKER
    if circuit_key and breaker.is_open(circuit_key):
        raise ResilientHttpError(f"circuit open for {circuit_key}")

    req_headers: dict[str, str] = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept": "*/*",
    }
    if referer:
        req_headers["Referer"] = referer
    if headers:
        req_headers.update(headers)

    last_error: Exception | None = None
    attempts = max(1, retries + 1)
    for _ in range(attempts):
        # Channel 1: stdlib urllib
        try:
            req = Request(url, headers=req_headers)
            with opener(req, timeout=timeout) as response:
                raw = response.read()
            text = raw.decode(encoding, errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
            if circuit_key:
                breaker.record_success(circuit_key)
            return text
        except Exception as exc:
            last_error = exc

        # Channel 2: system curl fallback (different TLS fingerprint)
        if allow_curl_fallback and opener is urlopen and _CURL_EXECUTABLE:
            try:
                raw = _curl_fetch_bytes(url, headers=req_headers, timeout=timeout)
                text = raw.decode(encoding, errors="replace")
                if circuit_key:
                    breaker.record_success(circuit_key)
                return text
            except Exception as exc:
                last_error = exc

    if circuit_key:
        breaker.record_failure(circuit_key)
    raise ResilientHttpError(f"upstream request failed for {url}") from last_error


def fetch_json_resilient(
    url: str,
    *,
    referer: str | None = None,
    headers: dict[str, str] | None = None,
    encoding: str = "utf-8",
    timeout: float = 8.0,
    retries: int = 0,
    circuit_key: str | None = None,
    circuit_breaker: CircuitBreaker | None = None,
    opener: Callable[..., Any] = urlopen,
    allow_curl_fallback: bool = True,
) -> Any:
    """Fetch and parse JSON via ``fetch_text_resilient``."""

    text = fetch_text_resilient(
        url,
        referer=referer,
        headers=headers,
        encoding=encoding,
        timeout=timeout,
        retries=retries,
        circuit_key=circuit_key,
        circuit_breaker=circuit_breaker,
        opener=opener,
        allow_curl_fallback=allow_curl_fallback,
    )
    try:
        return json.loads(text)
    except ValueError as exc:
        raise ResilientHttpError("invalid JSON response") from exc

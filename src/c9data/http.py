"""Throttled, cached, backing-off HTTP client with injectable clock and transport."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import httpx

from c9data.paths import atomic_output

USER_AGENT = "c9-stl-hackathon-dataset/0.1 (local research pipeline)"


class ApiError(RuntimeError):
    """A non-retryable API error. Never cached."""


class RateLimited(RuntimeError):
    """Raised internally when a response asks us to slow down."""


class CacheMiss(RuntimeError):
    """Offline mode and the request is not cached."""


def user_agent(contact: str | None = None) -> str:
    return f"{USER_AGENT} {contact.strip()}" if contact and contact.strip() else USER_AGENT


def cache_key(url: str, params: Mapping[str, Any] | None = None) -> str:
    """Stable key, independent of parameter order."""
    items = sorted((str(k), str(v)) for k, v in (params or {}).items())
    return hashlib.sha256(json.dumps([url, items]).encode()).hexdigest()


def default_classify(resp: httpx.Response) -> None:
    """Raise RateLimited / ApiError for failed responses; return None when OK."""
    if resp.status_code == 429 or resp.status_code >= 500:
        raise RateLimited(f"HTTP {resp.status_code}")
    if resp.status_code >= 400:
        raise ApiError(f"HTTP {resp.status_code}")
    ctype = resp.headers.get("content-type", "")
    if "json" in ctype:
        try:
            body = resp.json()
        except ValueError:
            return
        if isinstance(body, dict) and isinstance(body.get("error"), dict):
            code = str(body["error"].get("code", ""))
            if code == "ratelimited":
                raise RateLimited(code)
            raise ApiError(code or "api error")


class ThrottledClient:
    def __init__(
        self,
        *,
        user_agent: str = USER_AGENT,
        min_interval: float = 3.0,
        cache_dir: Path | None = None,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        backoff_base: float = 30.0,
        max_tries: int = 5,
        classify: Callable[[httpx.Response], None] = default_classify,
        offline: bool = False,
        timeout: float = 60.0,
    ):
        self.min_interval = min_interval
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self._clock = clock
        self._sleep = sleep
        self.backoff_base = backoff_base
        self.max_tries = max_tries
        self._classify = classify
        self.offline = offline
        self._last_start: float | None = None
        self.requests = 0
        self.cache_hits = 0
        self._client = httpx.Client(
            headers={"User-Agent": user_agent}, transport=transport, timeout=timeout, follow_redirects=True
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> ThrottledClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _cache_path(self, key: str) -> Path | None:
        return self.cache_dir / key[:2] / f"{key}.bin" if self.cache_dir else None

    def _throttle(self) -> None:
        if self._last_start is not None:
            wait = self._last_start + self.min_interval - self._clock()
            if wait > 0:
                self._sleep(wait)
        self._last_start = self._clock()

    def get_bytes(
        self,
        url: str,
        params: Mapping[str, Any] | None = None,
        *,
        use_cache: bool = True,
        validate: Callable[[bytes], object] | None = None,
    ) -> bytes:
        """GET with throttle, backoff and disk cache.

        ``validate`` must raise ``ApiError`` for a body the caller cannot use; a body that fails it
        is never cached, and a cached body that fails it is discarded and treated as a miss.
        """
        key = cache_key(url, params)
        path = self._cache_path(key) if use_cache else None
        if path is not None and path.is_file():
            cached = path.read_bytes()
            try:
                if validate is not None:
                    validate(cached)
            except ApiError:
                path.unlink(missing_ok=True)
            else:
                self.cache_hits += 1
                return cached
        if self.offline:
            raise CacheMiss(url)
        for attempt in range(1, self.max_tries + 1):
            self._throttle()
            self.requests += 1
            resp = self._client.get(url, params=dict(params or {}))
            try:
                self._classify(resp)
            except RateLimited as e:
                if attempt == self.max_tries:
                    raise ApiError(f"rate limited after {attempt} tries: {e}") from e
                self._sleep(self.backoff_base * attempt)
                continue
            body = resp.content
            if validate is not None:
                validate(body)
            if path is not None:
                path.parent.mkdir(parents=True, exist_ok=True)
                # Preserve the cache's existing temp-file behavior on write or replace failure.
                with atomic_output(path, cleanup=False) as tmp:
                    tmp.write_bytes(body)
            return body
        raise AssertionError("unreachable")

    def get_json(
        self,
        url: str,
        params: Mapping[str, Any] | None = None,
        *,
        use_cache: bool = True,
        check: Callable[[Any], object] | None = None,
    ) -> Any:
        """GET and parse JSON. A body that is not JSON, or that ``check`` rejects with ApiError, is never cached."""

        def validate(body: bytes) -> None:
            try:
                parsed = json.loads(body)
            except ValueError as e:
                raise ApiError(f"response is not JSON: {e}") from e
            if check is not None:
                check(parsed)

        return json.loads(self.get_bytes(url, params, use_cache=use_cache, validate=validate))

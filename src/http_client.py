"""Uprzejmy klient HTTP: limity czasu, odstępy między zapytaniami,
2–3 ponowienia z backoff przy 429/5xx, zatrzymanie adaptera przy 403."""
from __future__ import annotations

import time

import requests

USER_AGENT = ("GratisWarszawa/1.0 (+https://github.com/; prywatny agregator promocji, "
              "1 zapytanie/s, kontakt przez repozytorium)")


class SourceBlocked(Exception):
    """403 / blokada — adapter musi się zatrzymać (nie omijamy blokad)."""


class SourceError(Exception):
    pass


class PoliteSession:
    def __init__(self, min_interval: float = 1.0, timeout: float = 30.0, retries: int = 3):
        self.s = requests.Session()
        self.s.headers.update({
            "User-Agent": USER_AGENT,
            "Accept-Language": "pl-PL,pl;q=0.9",
        })
        self.min_interval = min_interval
        self.timeout = timeout
        self.retries = retries
        self._last = 0.0

    def get(self, url: str, **kw) -> requests.Response:
        if not url.startswith("https://"):
            raise SourceError(f"Dozwolone tylko https: {url}")
        last_exc: Exception | None = None
        for attempt in range(self.retries):
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            try:
                r = self.s.get(url, timeout=self.timeout, **kw)
            except requests.RequestException as e:
                last_exc = e
                time.sleep(2 ** attempt * 2)
                continue
            if r.status_code == 403:
                raise SourceBlocked(f"403 Forbidden: {url}")
            if r.status_code == 429 or r.status_code >= 500:
                retry_after = r.headers.get("Retry-After")
                delay = float(retry_after) if retry_after and retry_after.isdigit() else 2 ** attempt * 3
                last_exc = SourceError(f"HTTP {r.status_code}: {url}")
                time.sleep(min(delay, 60))
                continue
            if r.status_code >= 400:
                raise SourceError(f"HTTP {r.status_code}: {url}")
            return r
        raise SourceError(f"Nie udało się pobrać po {self.retries} próbach: {url} ({last_exc})")

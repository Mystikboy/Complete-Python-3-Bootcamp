"""Detect when a card's T&C / product pages change.

The app fingerprints each source URL listed for a card (official T&C pages
first) and compares it with the fingerprint saved last time. A change does not
say *what* changed - it tells you (or the monthly research task) which card to
re-read. Fingerprints live in the shared data folder so both of you see them.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

from .reference import CardTerms

USER_AGENT = "Mozilla/5.0 (compatible; CardTracker/1.0; personal T&C change check)"


def url_key(url: str) -> str:
    return hashlib.sha1(url.encode()).hexdigest()[:16]


def normalise_html(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", html)
    html = re.sub(r"(?s)<!--.*?-->", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", html)
    text = re.sub(r"&[a-z#0-9]+;", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def fingerprint(content: bytes, content_type: str) -> str:
    if "html" in content_type or content[:200].lstrip().lower().startswith((b"<!doctype", b"<html")):
        content = normalise_html(content.decode("utf-8", errors="replace")).encode()
    return hashlib.sha256(content).hexdigest()


@dataclass
class SourceCheck:
    card_id: str
    url: str
    status: str  # new | unchanged | changed | error
    sha256: str = ""
    previous: str = ""
    error: str = ""
    checked_at: str = ""


def check_sources(terms: CardTerms, snapshots: dict[str, dict[str, Any]], session=None,
                  official_only: bool = False) -> list[SourceCheck]:
    import requests

    sess = session or requests.Session()
    out = []
    for url in terms.sources:
        if official_only and any(b in url for b in ("milelion", "mainlymiles", "moneysmart", "singsaver", "suitesmile")):
            continue
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        prev = snapshots.get(url_key(url), {}).get("sha256", "")
        try:
            resp = sess.get(url, headers={"User-Agent": USER_AGENT}, timeout=25)
            if resp.status_code >= 400:
                out.append(SourceCheck(terms.id, url, "error", previous=prev,
                                       error=f"HTTP {resp.status_code}", checked_at=now))
                continue
            digest = fingerprint(resp.content, resp.headers.get("Content-Type", ""))
        except Exception as exc:  # network errors, blocked hosts...
            out.append(SourceCheck(terms.id, url, "error", previous=prev, error=str(exc)[:200], checked_at=now))
            continue
        status = "new" if not prev else ("unchanged" if prev == digest else "changed")
        out.append(SourceCheck(terms.id, url, status, digest, prev, checked_at=now))
    return out


def snapshot_record(check: SourceCheck) -> dict[str, Any]:
    return {"url": check.url, "card_id": check.card_id, "sha256": check.sha256, "fetched_at": check.checked_at}


def staleness(terms: CardTerms, today: date, stale_days: int) -> tuple[int | None, bool]:
    if not terms.last_verified:
        return None, True
    age = (today - terms.last_verified).days
    return age, age > stale_days

"""Helpers shared by the source parsers. Parsers are pure: payload in, RawJobs out."""

from __future__ import annotations

import html
import re
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

_MOJIBAKE = re.compile("[Â-ô][\u0080-¿]")


def fix_mojibake(text: str) -> str:
    """Undo UTF-8 text that was decoded as Latin-1 ("â\\x80\\x94" back to "—").

    Applied only when the telltale byte pairs are present and the round trip succeeds,
    so correct text is never touched.
    """
    if not _MOJIBAKE.search(text):
        return text
    try:
        return text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


def unescape_html(text: str) -> str:
    """Greenhouse returns its HTML entity-escaped ("&lt;p&gt;")."""
    return html.unescape(text) if "&lt;" in text else text


def from_epoch(value: Any) -> datetime | None:
    """Seconds or milliseconds since the epoch, to an aware UTC datetime."""
    if value in (None, "", 0):
        return None
    number = float(value)
    if number > 1e11:  # milliseconds (Lever)
        number /= 1000
    return datetime.fromtimestamp(number, UTC)


def from_iso(value: Any) -> datetime | None:
    """ISO 8601 to an aware datetime; naive values are taken as UTC."""
    if not value:
        return None
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def join_nonempty(parts: Iterable[Any], sep: str = "; ") -> str:
    seen: list[str] = []
    for part in parts:
        text = str(part).strip() if part is not None else ""
        if text and text not in seen:
            seen.append(text)
    return sep.join(seen)


def salary_range(low: Any, high: Any, currency: str | None, period: str | None = None) -> str:
    """Human-readable salary from numeric bounds; empty when neither bound is set."""
    bounds = [f"{int(v):,}" for v in (low, high) if isinstance(v, int | float) and v > 0]
    if not bounds:
        return ""
    text = " - ".join(dict.fromkeys(bounds))
    return join_nonempty([currency, text, period], sep=" ")

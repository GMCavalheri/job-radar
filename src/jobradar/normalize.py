"""Pure text normalisation: HTML to text, and the hashes used for deduplication."""

from __future__ import annotations

import hashlib
import re
import unicodedata

from selectolax.lexbor import LexborHTMLParser

# Tags that start a new line when an ad's HTML is flattened to text.
_BLOCK_TAG = re.compile(
    r"<(?:/?(?:p|div|h[1-6]|ul|ol|tr|table|section|article|blockquote)|br\s*/?)(?=[\s>/])[^>]*>",
    re.IGNORECASE,
)
_HEADING_END = re.compile(r"</h[1-6]\s*>", re.IGNORECASE)
_DOUBLE_COLON = re.compile(r"([:?!.])\s*:$", re.MULTILINE)
_LONE_BULLET = re.compile(r"^-\n+(?=\S)", re.MULTILINE)
_LIST_ITEM = re.compile(r"<li(?=[\s>])[^>]*>", re.IGNORECASE)
_SPACES = re.compile(r"[ \t\u00a0\u200b]+")
_BLANK_LINES = re.compile(r"\n{3,}")
_NON_ALNUM = re.compile(r"[^0-9a-z+#]+")
_COMPANY_SUFFIXES = frozenset(
    {"inc", "llc", "ltd", "limited", "gmbh", "corp", "corporation", "co", "sa", "bv", "ag", "plc"}
)


def html_to_text(html: str) -> str:
    """Flatten an ad's HTML to plain text, one paragraph or list item per line.

    List items become lines starting with ``- `` so later stages can tell bullet lists
    (where requirements usually live) from prose.
    """
    if not html.strip():
        return ""
    # A colon closes each HTML heading, so later stages can tell headings from content even
    # when the heading's words are unfamiliar ("Industry", "Your toolbox").
    marked = _HEADING_END.sub(":\n", html)
    marked = _LIST_ITEM.sub("\n- ", _BLOCK_TAG.sub("\n", marked))
    tree = LexborHTMLParser(marked)
    for node in tree.css("script, style"):
        node.decompose()
    body = tree.body
    raw = body.text(separator="") if body is not None else ""
    lines = (_SPACES.sub(" ", line).strip() for line in raw.splitlines())
    text = _DOUBLE_COLON.sub(r"\1", "\n".join(lines))
    text = _LONE_BULLET.sub("- ", text)  # <li><p>text</p></li> -> "- text"
    return _BLANK_LINES.sub("\n\n", text).strip()


def fold(text: str) -> str:
    """Lowercase, strip accents and keep only letters, digits, ``+`` and ``#`` as tokens."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return _NON_ALNUM.sub(" ", ascii_only).strip()


def normalize_company(name: str) -> str:
    """Company name folded, with legal suffixes ("Inc.", "GmbH") removed."""
    tokens = [t for t in fold(name).split() if t not in _COMPANY_SUFFIXES]
    return " ".join(tokens)


def _sha256(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def dedupe_key(title: str, company: str) -> str:
    """Identity of a posting across sources: the same role at the same company."""
    return _sha256(normalize_company(company), fold(title))


def content_hash(title: str, company: str, text: str, location: str = "", salary: str = "") -> str:
    """Changes whenever the ad's wording, hiring region or salary changes, ignoring case and
    whitespace. Location is included because eligibility is read from it."""
    return _sha256(
        fold(title),
        normalize_company(company),
        " ".join(fold(text).split()),
        fold(location),
        fold(salary),
    )

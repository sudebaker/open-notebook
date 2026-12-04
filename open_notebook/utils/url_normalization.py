"""Link URL normalization shared by duplicate checks and the research cache.

Duplicate detection (issue #257) and the per-notebook URL cache must agree on
when two spellings are the same link, so the normalizer lives in one module
outside the API layer: both ``api/routers/sources.py`` and the domain can
import it without a circular dependency.
"""

import re
from urllib.parse import urlparse, urlunparse

_PERCENT_ESCAPE_RE = re.compile(r"%([0-9A-Fa-f]{2})")

# RFC 3986 unreserved characters: the only percent-encodings safe to normalize.
_UNRESERVED_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
)


def _decode_unreserved(text: str) -> str:
    """Percent-decode only unreserved characters.

    Decoding reserved characters (%2F, %3F, %23, ...) would conflate distinct
    resources, so those escapes are left intact (uppercased for stability).
    """

    def _repl(match: re.Match) -> str:
        char = chr(int(match.group(1), 16))
        return char if char in _UNRESERVED_CHARS else match.group(0).upper()

    return _PERCENT_ESCAPE_RE.sub(_repl, text)


def normalize_source_url(url: str) -> str:
    """Normalize a link URL for duplicate comparison (Issue #257).

    Lowercases scheme/host, strips the default port (80 for http, 443 for
    https), trailing slashes, fragments, tracking query params (utm_*), and
    percent-encoding noise on unreserved characters so that
    trivially-different spellings of the same link still match. Never raises:
    unparsable input falls back to a lowercased strip so the duplicate probe
    stays fail-open.
    """
    raw = url.strip()
    try:
        parsed = urlparse(raw)
        scheme = (parsed.scheme or "http").lower()
        host = (parsed.hostname or "").lower()
        if not host:
            return raw.lower()
        try:
            port_number = parsed.port
        except ValueError:
            port_number = None
        is_default_port = (scheme == "http" and port_number == 80) or (
            scheme == "https" and port_number == 443
        )
        port = f":{port_number}" if port_number and not is_default_port else ""
        path = _decode_unreserved(parsed.path).rstrip("/") or ""
        query_parts = sorted(
            _decode_unreserved(p)
            for p in parsed.query.split("&")
            if p and not _decode_unreserved(p).lower().startswith("utm_")
        )
        return urlunparse(
            (scheme, f"{host}{port}", path, "", "&".join(query_parts), "")
        )
    except Exception:
        return raw.lower()

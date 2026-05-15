from __future__ import annotations

import re
from dataclasses import dataclass


PGP_SIGNED_HEADER = "-----BEGIN PGP SIGNED MESSAGE-----"
PGP_SIG_HEADER = "-----BEGIN PGP SIGNATURE-----"


@dataclass(frozen=True)
class PgpStripResult:
    ok: bool
    body: str
    error: str | None = None


def strip_cleartext_signed_body(raw_text: str) -> PgpStripResult:
    """
    Extract the cleartext payload from a PGP cleartext-signed message.

    This does not verify signature; it only strips the wrapper.
    """
    if not raw_text:
        return PgpStripResult(ok=False, body="", error="Empty file")

    start = raw_text.find(PGP_SIGNED_HEADER)
    if start == -1:
        # Not a PGP cleartext-signed message; return whole text.
        return PgpStripResult(ok=True, body=raw_text, error=None)

    sig = raw_text.find(PGP_SIG_HEADER, start)
    if sig == -1:
        return PgpStripResult(ok=False, body="", error="Missing PGP signature block")

    # Body begins after the header section. Cleartext format includes:
    # -----BEGIN PGP SIGNED MESSAGE-----
    # Hash: ...
    #
    # <body>
    header_end = raw_text.find("\n\n", start)
    if header_end == -1 or header_end > sig:
        # Some files use \r\n
        header_end = raw_text.find("\r\n\r\n", start)
        if header_end == -1 or header_end > sig:
            return PgpStripResult(ok=False, body="", error="Could not locate end of PGP signed header")

    body = raw_text[header_end:].strip()

    # Remove signature section if included
    body = body.split(PGP_SIG_HEADER, 1)[0].strip()

    # Cleartext signing can dash-escape lines beginning with '-'.
    # This format uses "- " prefix escaping. Undo it conservatively.
    body = re.sub(r"(?m)^\- ", "", body)

    return PgpStripResult(ok=True, body=body, error=None)


def is_empty_responsive_body(body: str) -> bool:
    """
    Per X README: empty between PGP header + signature means no responsive records.
    In practice, many files contain an empty JSON array `[ ]`.
    """
    if body is None:
        return True
    s = body.strip()
    if not s:
        return True

    # Common patterns
    if s in ("[]", "[ ]"):
        return True
    # Sometimes `[  ]` with arbitrary whitespace
    if re.fullmatch(r"\[\s*\]", s):
        return True
    return False


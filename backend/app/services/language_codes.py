from __future__ import annotations

import re
from typing import Optional

_AUTO_SENTINELS = {"", "auto", "und", "unknown", "none", "null"}
_CODE_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")


def is_explicit_source(code: Optional[str]) -> bool:
    """True when the caller selected a language instead of asking for detection."""
    return bool(code) and code.strip().lower() not in _AUTO_SENTINELS


def is_plausible_language_code(code: Optional[str]) -> bool:
    if not code or not code.strip():
        return False
    return bool(_CODE_RE.match(code.strip().replace("_", "-")))

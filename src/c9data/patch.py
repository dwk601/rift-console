"""Canonical patch labels.

Rule: canonical ``"<major>.<minor>"`` without zero padding.
``YY.S1.n`` with YY in 20..29 -> ``(YY-10).n``; ``AA.BB`` with AA in 20..29 -> ``(AA-10).int(BB)``;
otherwise ``AA.int(BB)``; empty -> None; any other shape raises ValueError.
Only the two-digit year forms 20..29 are shifted, so canonical output (major < 20 or >= 30) is a
fixed point: ``canonical_patch(canonical_patch(x)) == canonical_patch(x)``.
"""

from __future__ import annotations

import re
from typing import NamedTuple

_SEASON_RE = re.compile(r"^(\d{2})\.S\d+\.(\d+)$", re.ASCII)
_PLAIN_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})$", re.ASCII)
_YEAR_OFFSET = 10
_YEAR_FIRST, _YEAR_LAST = 20, 29


class Patch(NamedTuple):
    canonical: str
    major: int
    minor: int


def parse_patch(raw: object) -> Patch | None:
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    m = _SEASON_RE.match(s)
    if m:
        year = int(m.group(1))
        if not _YEAR_FIRST <= year <= _YEAR_LAST:
            raise ValueError(f"unknown patch shape: {raw!r}")
        major, minor = year - _YEAR_OFFSET, int(m.group(2))
    else:
        m = _PLAIN_RE.match(s)
        if not m:
            raise ValueError(f"unknown patch shape: {raw!r}")
        major, minor = int(m.group(1)), int(m.group(2))
        if _YEAR_FIRST <= major <= _YEAR_LAST:
            major -= _YEAR_OFFSET
    return Patch(f"{major}.{minor}", major, minor)


def canonical_patch(raw: object) -> str | None:
    p = parse_patch(raw)
    return None if p is None else p.canonical

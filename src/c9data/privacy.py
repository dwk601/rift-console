"""Privacy rules: forbidden column names and person-handle value checks."""

from __future__ import annotations

import re
from collections.abc import Iterable

FORBIDDEN_COLUMN_RE = re.compile(
    r"puuid|externallink|realname|nativename|birth|nationality|residency|country"
    r"|social|twitter|mvp|caster|interview|statspage",
    re.IGNORECASE,
)
_WORD_SPLIT_RE = re.compile(r"[^A-Za-z0-9]+|(?<=[a-z0-9])(?=[A-Z])")
PAREN_NAME_RE = re.compile(r"^.+ \(.+\)$")


def forbidden_column_reason(name: str) -> str | None:
    """Return why a column name is forbidden, or None."""
    # also match with separators removed, so real_name / stats_page are caught like realname / statspage
    m = FORBIDDEN_COLUMN_RE.search(name) or FORBIDDEN_COLUMN_RE.search(re.sub(r"[^A-Za-z0-9]", "", name))
    if m:
        return f"matches forbidden pattern {m.group(0)!r}"
    if any(w.lower() in ("link", "links") for w in _WORD_SPLIT_RE.split(name) if w):
        return "contains the word 'link'"
    return None


def check_columns(names: Iterable[str]) -> list[str]:
    """Return one message per forbidden column name."""
    out = []
    for n in names:
        why = forbidden_column_reason(n)
        if why:
            out.append(f"column {n!r} {why}")
    return out


def parenthesised_names(values: Iterable[object]) -> list[str]:
    """Return values shaped like 'Handle (Real Name)'. Apply to person_handle columns only."""
    return [v for v in values if isinstance(v, str) and PAREN_NAME_RE.match(v)]

"""Name helpers: stripping, key normalisation and champion resolution."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

_NON_ALNUM_RE = re.compile(r"[\W_]+", re.UNICODE)
STANDARD_CHAMPION_MAX_ID = 10_000


class UnknownChampion(KeyError):
    pass


def strip_name(value: str | None) -> str | None:
    """Strip surrounding whitespace; empty and 'None' become None."""
    if value is None:
        return None
    s = value.strip()
    return None if s in ("", "None") else s


def norm_key(value: str | None) -> str:
    """Casefolded, alphanumeric-only key (team-name matching)."""
    return _NON_ALNUM_RE.sub("", (value or "").casefold())


class ChampionResolver:
    """Resolve champion names to CommunityDragon ids (0 < id < 10_000).

    Exact name first, then casefolded name or alias. None/empty -> None;
    anything else unknown raises UnknownChampion.
    """

    def __init__(self, rows: Iterable[Mapping[str, Any]]):
        self._exact: dict[str, int] = {}
        self._fold: dict[str, int] = {}
        for r in rows:
            cid = int(r["id"])
            if not 0 < cid < STANDARD_CHAMPION_MAX_ID:
                continue
            name = r.get("name")
            if isinstance(name, str):
                self._exact.setdefault(name, cid)
                self._fold.setdefault(name.casefold(), cid)
            alias = r.get("alias")
            if isinstance(alias, str):
                self._fold.setdefault(alias.casefold(), cid)

    def resolve(self, name: str | None) -> int | None:
        n = strip_name(name)
        if n is None:
            return None
        if n in self._exact:
            return self._exact[n]
        hit = self._fold.get(n.casefold())
        if hit is None:
            raise UnknownChampion(n)
        return hit

"""Normalize raw CommunityDragon JSON into table rows (pure functions)."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from typing import Any

from c9data.names import STANDARD_CHAMPION_MAX_ID
from c9data.patch import parse_patch
from c9data.sources.cdragon.common import VERSION_RE

STANDARD_ITEM_MAX_ID = 10_000


def patch_from_version(version: str) -> tuple[str, int, int]:
    """'16.23.123+branch...' -> ('16.23', 16, 23). Raises on an unknown shape."""
    m = VERSION_RE.match(version.strip())
    if not m:
        raise ValueError(f"unknown content version: {version!r}")
    p = parse_patch(f"{m.group(1)}.{m.group(2)}")
    assert p is not None
    return p.canonical, p.major, p.minor


def _join(values: Iterable[Any] | None) -> str | None:
    return None if values is None else "|".join(str(v) for v in values)


def _int(v: Any) -> int | None:
    return None if v is None else int(v)


def _head(patch: tuple[str, int, int], source_dir: str) -> dict[str, Any]:
    return {"patch": patch[0], "patch_major": patch[1], "patch_minor": patch[2], "source_dir": source_dir}


def champions(raw: list[Mapping[str, Any]], patch: tuple[str, int, int], source_dir: str) -> list[dict[str, Any]]:
    return [
        {
            **_head(patch, source_dir),
            "id": int(r["id"]),
            "name": r.get("name"),
            "alias": r.get("alias"),
            "roles": _join(r.get("roles")),
            "is_standard": 0 < int(r["id"]) < STANDARD_CHAMPION_MAX_ID,
        }
        for r in raw
    ]


def items(raw: list[Mapping[str, Any]], patch: tuple[str, int, int], source_dir: str) -> list[dict[str, Any]]:
    canonical: dict[str, int] = {}
    for r in raw:
        name = r.get("name")
        if isinstance(name, str) and name.strip():
            canonical[name] = min(int(r["id"]), canonical.get(name, int(r["id"])))
    rows = []
    for r in raw:
        iid = int(r["id"])
        name = r.get("name")
        rows.append(
            {
                **_head(patch, source_dir),
                "id": iid,
                "name": name,
                "price": _int(r.get("price")),
                "price_total": _int(r.get("priceTotal")),
                "in_store": r.get("inStore"),
                "active": r.get("active"),
                "is_enchantment": r.get("isEnchantment"),
                "required_champion": r.get("requiredChampion"),
                "categories": _join(r.get("categories")),
                "from_ids": _join(r.get("from")),
                "to_ids": _join(r.get("to")),
                "is_sr": iid < STANDARD_ITEM_MAX_ID,
                "is_name_canonical": isinstance(name, str) and canonical.get(name) == iid,
            }
        )
    return rows


def perks(raw: list[Mapping[str, Any]], patch: tuple[str, int, int], source_dir: str) -> list[dict[str, Any]]:
    return [
        {
            **_head(patch, source_dir),
            "id": int(r["id"]),
            "name": r.get("name"),
            "major_change_patch_version": r.get("majorChangePatchVersion"),
            "short_desc": r.get("shortDesc"),
            "long_desc": r.get("longDesc"),
            "recommendation_descriptor": r.get("recommendationDescriptor"),
        }
        for r in raw
    ]


def perkstyles(raw: Any, patch: tuple[str, int, int], source_dir: str) -> list[dict[str, Any]]:
    styles = raw.get("styles", []) if isinstance(raw, Mapping) else raw
    return [
        {
            **_head(patch, source_dir),
            "id": int(r["id"]),
            "name": r.get("name"),
            "tooltip": r.get("tooltip"),
            "is_advanced": r.get("isAdvanced"),
            "allowed_sub_styles": _join(r.get("allowedSubStyles")),
            "default_page_name": r.get("defaultPageName"),
            "default_sub_style": _int(r.get("defaultSubStyle")),
            "default_perks": _join(r.get("defaultPerks")),
            "slots_json": json.dumps(r.get("slots"), separators=(",", ":"), sort_keys=True) if "slots" in r else None,
        }
        for r in styles
    ]


def summoner_spells(raw: list[Mapping[str, Any]], patch: tuple[str, int, int], source_dir: str) -> list[dict[str, Any]]:
    return [
        {
            **_head(patch, source_dir),
            "id": int(r["id"]),
            "name": r.get("name"),
            "description": r.get("description"),
            "summoner_level": _int(r.get("summonerLevel")),
            "cooldown": None if r.get("cooldown") is None else float(r["cooldown"]),
            "game_modes": _join(r.get("gameModes")),
        }
        for r in raw
    ]


BUILDERS = {
    "champion-summary": ("cdragon_champions", champions),
    "items": ("cdragon_items", items),
    "perks": ("cdragon_perks", perks),
    "perkstyles": ("cdragon_perkstyles", perkstyles),
    "summoner-spells": ("cdragon_summoner_spells", summoner_spells),
}

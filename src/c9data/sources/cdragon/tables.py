"""CommunityDragon table specs, all keyed by (patch, id)."""

from __future__ import annotations

from c9data.tables import Column, TableSpec

PATCH_COLUMNS = (
    Column("patch", "string", "patch", nullable=False),
    Column("patch_major", "int", "number", nullable=False),
    Column("patch_minor", "int", "number", nullable=False),
    Column("source_dir", "string", "text", nullable=False),
)
_KEY = ("patch", "id")


def _id() -> Column:
    return Column("id", "int", "id", nullable=False)


def specs() -> list[TableSpec]:
    return [
        TableSpec(
            "cdragon_champions",
            (
                *PATCH_COLUMNS,
                _id(),
                Column("name", "string", "champion"),
                Column("alias", "string", "text"),
                Column("roles", "string", "text"),
                Column("is_standard", "bool", "flag", nullable=False),
            ),
            _KEY,
            "Champion summary per patch. is_standard = 0 < id < 10000 (mode variants and the None placeholder are kept but flagged).",
        ),
        TableSpec(
            "cdragon_items",
            (
                *PATCH_COLUMNS,
                _id(),
                Column("name", "string", "text"),
                Column("price", "int", "number"),
                Column("price_total", "int", "number"),
                Column("in_store", "bool", "flag"),
                Column("active", "bool", "flag"),
                Column("is_enchantment", "bool", "flag"),
                Column("required_champion", "string", "text"),
                Column("categories", "string", "text"),
                Column("from_ids", "string", "text"),
                Column("to_ids", "string", "text"),
                Column("is_sr", "bool", "flag", nullable=False),
                Column("is_name_canonical", "bool", "flag", nullable=False),
            ),
            _KEY,
            "Items per patch. is_sr = id < 10000 (standard id space). is_name_canonical marks the lowest id carrying a non-empty name in that patch.",
        ),
        TableSpec(
            "cdragon_perks",
            (
                *PATCH_COLUMNS,
                _id(),
                Column("name", "string", "text"),
                Column("major_change_patch_version", "string", "text"),
                Column("short_desc", "string", "text"),
                Column("long_desc", "string", "text"),
                Column("recommendation_descriptor", "string", "text"),
            ),
            _KEY,
            "Runes (perks) per patch.",
        ),
        TableSpec(
            "cdragon_perkstyles",
            (
                *PATCH_COLUMNS,
                _id(),
                Column("name", "string", "text"),
                Column("tooltip", "string", "text"),
                Column("is_advanced", "bool", "flag"),
                Column("allowed_sub_styles", "string", "text"),
                Column("default_page_name", "string", "text"),
                Column("default_sub_style", "int", "id"),
                Column("default_perks", "string", "text"),
                Column("slots_json", "string", "text"),
            ),
            _KEY,
            "Rune trees (styles) per patch; slots_json holds the slot layout as compact JSON.",
        ),
        TableSpec(
            "cdragon_summoner_spells",
            (
                *PATCH_COLUMNS,
                _id(),
                Column("name", "string", "text"),
                Column("description", "string", "text"),
                Column("summoner_level", "int", "number"),
                Column("cooldown", "float", "number"),
                Column("game_modes", "string", "text"),
            ),
            _KEY,
            "Summoner spells per patch.",
        ),
    ]

"""Shared constants for the CommunityDragon source."""

from __future__ import annotations

import re

BASE_URL = "https://raw.communitydragon.org"
GAME_DATA = "plugins/rcp-be-lol-game-data/global/default/v1"
# The only files ever requested per patch directory (never a directory listing).
DATA_FILES = ("champion-summary", "items", "perks", "perkstyles", "summoner-spells")
META_FILE = "content-metadata"
ALL_FILES = (*DATA_FILES, META_FILE)
ALLOWED_BASENAMES = frozenset(f"{f}.json" for f in ALL_FILES)
LATEST = "latest"

_MINORS = {
    15: (*range(1, 4), *range(5, 12), *range(13, 18), 20),
    16: (*range(1, 4), *range(5, 12), *range(13, 17), 20),
}
DEFAULT_PATCHES: tuple[str, ...] = tuple(f"{maj}.{mn}" for maj, mns in _MINORS.items() for mn in mns)

PATCH_ARG_RE = re.compile(r"^\d{1,2}\.\d{1,2}$")
VERSION_RE = re.compile(r"^(\d{1,2})\.(\d{1,2})(?:\.|\+|$)")


def url_for(dir_name: str, file_stem: str) -> str:
    if file_stem == META_FILE:
        return f"{BASE_URL}/{dir_name}/{META_FILE}.json"
    return f"{BASE_URL}/{dir_name}/{GAME_DATA}/{file_stem}.json"


def patch_sort_key(p: str) -> tuple[int, int]:
    a, b = p.split(".")
    return int(a), int(b)

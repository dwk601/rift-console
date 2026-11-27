# CommunityDragon (`cdragon`)

Riot's static game data (champions, items, runes, summoner spells) mirrored by
[CommunityDragon](https://www.communitydragon.org/). Content is Riot's; it is fetched locally and
never committed. Used to resolve champion, item and rune ids to names per patch.

## What is fetched

Per patch directory `https://raw.communitydragon.org/<patch>/`, exactly these six files, never a
directory listing:

- `plugins/rcp-be-lol-game-data/global/default/v1/{champion-summary,items,perks,perkstyles,summoner-spells}.json`
- `content-metadata.json`

Patch set: the committed default list in `c9data.sources.cdragon.common.DEFAULT_PATCHES`
plus `latest`, which is resolved to a
patch through its `content-metadata.json` version. `--patches` adds more. If `latest`
equals a listed patch it is not stored twice. The script reads no other source's output.

Frozen patch directories are fetched once (raw files are reused); `latest` is refetched on every run.
Politeness: 1 request/s, project User-Agent. `--offline` rebuilds the tables from `raw/cdragon` with
zero requests.

## Outputs

`$C9_DATA_DIR/raw/cdragon/<dir>/*.json` (as served) and `$C9_DATA_DIR/processed/cdragon/`:
`cdragon_champions`, `cdragon_items`, `cdragon_perks`, `cdragon_perkstyles`,
`cdragon_summoner_spells` (all keyed by `(patch, id)`, with `patch` canonical `<major>.<minor>`,
`patch_major`, `patch_minor`, `source_dir`) and `_source.json` (latest version, per-file sha256,
requested URLs, request count, row counts).

- Champions: all rows kept; `is_standard` = `0 < id < 10000` (mode variants and placeholders are flagged, not dropped). Standard names are unique per patch.
- Items: `is_sr` = `id < 10000`; `is_name_canonical` marks the lowest id carrying a given non-empty
  name in a patch (names are not unique across ids), so name-to-id resolution is deterministic.
- Summoner spells: repeated ids are deduplicated only when the kept columns agree; conflicting repeats fail.

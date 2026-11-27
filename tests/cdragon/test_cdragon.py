"""Synthetic CommunityDragon tests: invented JSON, fake transport, no network."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pyarrow.parquet as pq
import pytest

from c9data import paths
from c9data.http import ThrottledClient
from c9data.registry import Context
from c9data.sources.cdragon import common, fetch, normalize
from c9data.sources.cdragon.tables import specs
from c9data.sources.cdragon.validate import validate

LATEST_VERSION = "16.23.1+branch.x"


def payload(file: str, patch: str) -> object:
    if file == "content-metadata.json":
        return {"version": f"{patch}.1+branch.x"}
    if file == "champion-summary.json":
        return [
            {"id": -1, "name": "None", "alias": "None", "roles": []},
            {"id": 1, "name": "Alpha", "alias": "Alpha", "roles": ["mage", "support"]},
            {"id": 2, "name": "Beta Two", "alias": "BetaTwo", "roles": []},
            {"id": 60001, "name": "Alpha", "alias": "Alpha", "roles": []},
        ]
    if file == "items.json":
        return [
            {"id": 1001, "name": "Boots", "price": 300, "priceTotal": 300, "inStore": True, "from": [], "to": [3006], "categories": ["Boots"]},
            {"id": 221001, "name": "Boots", "price": 1, "from": [], "to": []},
            {"id": 3006, "name": "Fancy Boots", "from": [1001]},
            {"id": 2007, "name": ""},
            {"id": 2008, "name": ""},
        ]
    if file == "perks.json":
        return [{"id": 9001, "name": "Rune", "majorChangePatchVersion": "", "shortDesc": "s", "longDesc": "l"}]
    if file == "perkstyles.json":
        return {"schemaVersion": 2, "styles": [{"id": 9100, "name": "Tree", "allowedSubStyles": [9200], "slots": [{"perks": [9001]}], "defaultSubStyle": 9200}]}
    if file == "summoner-spells.json":
        spell = {"id": 4, "name": "Hop", "summonerLevel": 7, "cooldown": 300, "gameModes": ["CLASSIC"]}
        return [spell, {**spell, "iconPath": "other"}]
    raise AssertionError(file)


class Cdn(httpx.BaseTransport):
    def __init__(self, latest: str = "16.23"):
        self.urls: list[str] = []
        self.latest = latest

    def handle_request(self, request):
        url = str(request.url)
        self.urls.append(url)
        rel = url.removeprefix(common.BASE_URL + "/")
        dir_name, rest = rel.split("/", 1)
        patch = self.latest if dir_name == "latest" else dir_name
        return httpx.Response(200, json=payload(rest.rsplit("/", 1)[-1], patch), request=request)


@pytest.fixture
def root(tmp_path: Path, monkeypatch) -> paths.Paths:
    c9 = tmp_path / "c9"
    return paths.Paths(tmp_path, c9, tmp_path / "grid")


def run(root, clock, cdn, extra=(), offline=False):
    client = ThrottledClient(min_interval=1.0, transport=cdn, clock=clock, sleep=clock.sleep, offline=offline)
    return fetch.run(root, extra, offline=offline, client=client)


@pytest.fixture
def small_defaults(monkeypatch):
    monkeypatch.setattr(common, "DEFAULT_PATCHES", ("15.1", "15.2"))


def test_default_patch_list():
    d = common.DEFAULT_PATCHES
    assert len(d) == 31 and len(set(d)) == 31
    assert [p for p in d if p.startswith("15.")] == [f"15.{n}" for n in (1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 13, 14, 15, 16, 17, 20)]
    assert [p for p in d if p.startswith("16.")] == [f"16.{n}" for n in (1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 13, 14, 15, 16, 20)]


def test_patch_args():
    assert fetch.parse_patch_args(["16.4,16.12", "15.4"]) == ["16.4", "16.12", "15.4"]
    with pytest.raises(ValueError):
        fetch.parse_patch_args(["sixteen"])
    with pytest.raises(ValueError):
        fetch.parse_patch_args(["16.4.1"])


def test_patch_from_version():
    assert normalize.patch_from_version(LATEST_VERSION) == ("16.23", 16, 23)
    assert normalize.patch_from_version("15.1.6494112+branch.releases-15-1") == ("15.1", 15, 1)
    with pytest.raises(ValueError):
        normalize.patch_from_version("garbage")


def test_plan_adds_latest_unless_listed():
    assert fetch.plan(["15.4"], "16.23")[-1] == ("16.23", "latest")
    assert ("15.4", "15.4") in fetch.plan(["15.4"], "16.23")
    assert fetch.plan([], "15.1").count(("15.1", "15.1")) == 1 and ("15.1", "latest") not in fetch.plan([], "15.1")


def test_fetch_requests_only_listed_files(root, clock, small_defaults):
    cdn = Cdn()
    doc = run(root, clock, cdn)
    assert doc["patches"] == ["15.1", "15.2", "16.23"] and doc["latest_patch"] == "16.23"
    assert len(cdn.urls) == 3 * 6 and len(set(cdn.urls)) == 18
    assert all(u.rsplit("/", 1)[-1] in common.ALLOWED_BASENAMES and not u.endswith("/") for u in cdn.urls)
    assert sorted(doc["urls"]) == sorted(cdn.urls)
    assert doc["requests_this_run"] == 18


def test_second_run_refetches_only_latest(root, clock, small_defaults):
    run(root, clock, Cdn())
    cdn = Cdn()
    run(root, clock, cdn)
    assert len(cdn.urls) == 6 and all("/latest/" in u for u in cdn.urls)


def test_extra_patches(root, clock, small_defaults):
    cdn = Cdn()
    doc = run(root, clock, cdn, ["16.4"])
    assert doc["patches"] == ["15.1", "15.2", "16.4", "16.23"] and len(cdn.urls) == 24


def test_latest_equal_to_listed_patch_is_not_duplicated(root, clock, small_defaults):
    doc = run(root, clock, Cdn(latest="15.2"))
    assert doc["patches"] == ["15.1", "15.2"] and doc["dirs"]["15.2"] == "15.2"


def test_offline_makes_no_requests(root, clock, small_defaults):
    run(root, clock, Cdn())
    cdn = Cdn()
    doc = run(root, clock, cdn, offline=True)
    assert cdn.urls == [] and doc["requests_this_run"] == 0 and len(doc["patches"]) == 3


def test_offline_without_raw_fails(root, clock, small_defaults):
    with pytest.raises(OSError):
        run(root, clock, Cdn(), offline=True)


def test_tables_and_flags(root, clock, small_defaults):
    run(root, clock, Cdn())
    out = root.processed("cdragon")
    for spec in specs():
        t = pq.read_table(out / f"{spec.name}.parquet")
        assert t.schema.equals(spec.schema)
    champs = pq.read_table(out / "cdragon_champions.parquet").to_pylist()
    at = {r["id"]: r for r in champs if r["patch"] == "15.1"}
    assert at[1]["is_standard"] and at[1]["roles"] == "mage|support"
    assert not at[60001]["is_standard"] and not at[-1]["is_standard"]
    items = {r["id"]: r for r in pq.read_table(out / "cdragon_items.parquet").to_pylist() if r["patch"] == "15.1"}
    assert items[1001]["is_name_canonical"] and items[1001]["is_sr"]
    assert not items[221001]["is_name_canonical"] and not items[221001]["is_sr"]
    assert not items[2007]["is_name_canonical"] and not items[2008]["is_name_canonical"]
    spells = pq.read_table(out / "cdragon_summoner_spells.parquet").to_pylist()
    assert len([r for r in spells if r["patch"] == "15.1"]) == 1
    styles = pq.read_table(out / "cdragon_perkstyles.parquet").to_pylist()[0]
    assert styles["allowed_sub_styles"] == "9200" and json.loads(styles["slots_json"]) == [{"perks": [9001]}]


def test_dedupe_rejects_conflicting_repeat():
    a = {"patch": "15.1", "id": 4, "name": "x"}
    assert fetch.dedupe("t", [a, dict(a)]) == ([a], 1)
    with pytest.raises(ValueError):
        fetch.dedupe("t", [a, {**a, "name": "y"}])


def ctx(root: paths.Paths) -> Context:
    return Context(root.c9_data_dir, root.c9_data_dir.parent / "grid", "cdragon")


@pytest.mark.parametrize("latest", ["16.23", "16.24"])
def test_validate_accepts_multiple_latest_patches(root, clock, small_defaults, latest):
    run(root, clock, Cdn(latest=latest))
    rep = validate(ctx(root))
    assert rep.ok, [c for c in rep.checks if not c.ok]
    assert rep.revisions["latest"].startswith(latest + ".")


def test_validate_catches_directory_listing_url(root, clock, small_defaults):
    run(root, clock, Cdn())
    f = root.processed("cdragon") / "_source.json"
    doc = json.loads(f.read_text())
    doc["urls"][0] = common.BASE_URL + "/15.1/"
    f.write_text(json.dumps(doc))
    rep = validate(ctx(root))
    assert any(not c.ok and "directory listing" in c.name for c in rep.checks)


def test_validate_catches_duplicate_champion_names(root, clock, small_defaults):
    run(root, clock, Cdn())
    import pyarrow as pa

    f = root.processed("cdragon") / "cdragon_champions.parquet"
    rows = pq.read_table(f).to_pylist()
    for r in rows:
        if r["patch"] == "15.1" and r["id"] == 2:
            r["name"] = "Alpha"
    pq.write_table(pa.Table.from_pylist(rows, schema=specs()[0].schema), f)
    rep = validate(ctx(root))
    assert any(not c.ok and "champion names unique" in c.name for c in rep.checks)


def test_validate_catches_missing_latest_version(root, clock, small_defaults):
    run(root, clock, Cdn())
    f = root.processed("cdragon") / "_source.json"
    doc = json.loads(f.read_text())
    doc["latest_version"] = ""
    f.write_text(json.dumps(doc))
    assert any(not c.ok and "latest resolved" in c.name for c in validate(ctx(root)).checks)


def test_validate_missing_source_fails(root):
    assert not validate(ctx(root)).ok

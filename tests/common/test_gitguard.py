import json
import uuid

import pytest

from c9data import gitguard
from c9data.tables import Column, TableSpec, write_table


def run(repo, stl):
    return gitguard.git_guard(repo, stl)


def test_clean_repo_passes(repo, stl_dir, stage_files):
    stage_files(repo, {"a.md": "hello 12 and 123\n"})
    r = run(repo, stl_dir)
    assert not r.failures and not r.skipped


def test_skipped_without_meta(repo, tmp_path, stage_files):
    stage_files(repo, {"a.md": "x\n"})
    r = run(repo, tmp_path / "nope")
    assert r.skipped and any("CONTENT GUARD SKIPPED" in n for n in r.notes) and not r.failures


@pytest.mark.parametrize("name", ["x.zst", "x.jsonl", "x.parquet", "x.sqlite", "x.duckdb", "moved/export.CSV", "moved/export.tsv"])
def test_forbidden_extensions_fail(repo, stl_dir, stage_files, name):
    stage_files(repo, {name: b"\0"})
    assert any("forbidden file type" in f for f in run(repo, stl_dir).failures)


def test_grid_dir_name_and_data_paths_fail(repo, stl_dir, stage_files):
    stage_files(
        repo,
        {
            f"{gitguard.GRID_DIR_NAME}/readme.md": "x",
            "data/other.txt": "x",
            "data/samples/lp_games.csv": "a\n",
            "data/samples/extra.csv": "a\n",
            "data/samples/ATTRIBUTION.md": "ok\n",
            "moved/row-counts.json": "{}\n",
        },
    )
    f = run(repo, stl_dir).failures
    assert any("GRID dir name" in x for x in f)
    assert "tracked row-count snapshot: moved/row-counts.json" in f
    assert any("under data/" in x and "other.txt" in x for x in f)
    assert any("under data/" in x and "extra.csv" in x for x in f)
    assert any("under data/" in x and "lp_games.csv" in x for x in f)
    assert not any("ATTRIBUTION" in x for x in f)


def test_series_uuid_and_team_ids_fail(repo, stl_dir, ids, stage_files):
    stage_files(
        repo,
        {
            "s.md": f"series {ids['series']}\n",
            "g.md": f"game {ids['game'].upper()}\n",
            "t.md": f"team={ids['team']}, ok\n",
            "f.txt": f"feed_{ids['series']}.x\n",
        },
    )
    f = run(repo, stl_dir).failures
    assert len(f) == 4
    assert any("s.md:1: tier S" in x for x in f)
    assert any("g.md:1: tier U" in x for x in f)
    assert any("t.md:1: tier N" in x for x in f)
    assert any("f.txt:1" in x for x in f)
    assert not any(ids["series"] in x or ids["team"] in x or ids["game"] in x for x in f)


def test_digits_in_hex_hash_pass(repo, stl_dir, ids, stage_files):
    stage_files(repo, {"h.md": f"sha deadbeef{ids['team']}cafe and x{ids['series']}\n and {ids['team']}0\n"})
    assert not run(repo, stl_dir).failures


def test_short_id_passes_and_is_reported(repo, stl_dir, ids, stage_files):
    stage_files(repo, {"p.md": f"number {ids['short']}\n"})
    r = run(repo, stl_dir)
    assert not r.failures
    assert any("NOT token-checked: 1 id values shorter than 5" in n for n in r.notes)


def test_lockfile_scans_all_grid_id_tiers_except_pypi_artifact_sizes(repo, stl_dir, ids, stage_files):
    artifact = (
        'sdist = { url = "https://files.pythonhosted.org/packages/example.tar.gz", '
        f'hash = "sha256:{"a" * 64}", size = {ids["team"]} }}\n'
    )
    stage_files(repo, {"uv.lock": f"size = {ids['series']}\nid = '{ids['game']}'\nnumeric = {ids['team']}\n" + artifact})
    assert run(repo, stl_dir).failures == [
        "uv.lock:1: tier S id (7 digits)",
        "uv.lock:2: tier U id (UUID shape)",
        "uv.lock:3: tier N id (5 digits)",
    ]


@pytest.mark.parametrize("path", [".env", "fixtures/.env.local", "db/.pgpass", "db/loader.dsn"])
def test_credential_files_fail_without_grid(repo, tmp_path, stage_files, path):
    stage_files(repo, {path: "# empty credential file\n"})
    assert run(repo, tmp_path / "absent").failures == [f"tracked credential file: {path}"]


@pytest.mark.parametrize(("path", "line", "kind"), [
    ("notes.txt", "postgres" + "ql://loader:{value}@db.example.invalid/c9", "PostgreSQL DSN with password"),
    ("notes.txt", "postgres" + "://db.example.invalid/c9?user=loader&password={value}", "PostgreSQL DSN with password"),
    ("settings.txt", "host=db.example.invalid user=loader password='{value} with spaces'", "PostgreSQL DSN with password"),
    (".env.example", "# export PGPASSWORD='{value}'", "secret value"),
    ("notes.txt", "-----BEGIN OPENSSH " + "PRIVATE KEY----- {value}", "secret value"),
])
def test_staged_secrets_fail_without_grid_and_are_not_printed(repo, tmp_path, stage_files, path, line, kind):
    value = "synthetic-credential-canary"
    stage_files(repo, {path: line.format(value=value) + "\n"})
    (repo / path).write_text("clean worktree\n")
    r = run(repo, tmp_path / "absent")
    assert r.failures == [f"{path}:1: tracked {kind}"]
    assert all(value not in msg for msg in r.failures + r.notes)


def test_credential_references_and_empty_template_pass_without_grid(repo, tmp_path, stage_files):
    stage_files(repo, {".env.example": (
        "# C9_POSTGRES_DSN=\n"
        "PGPASSWORD=${LOCAL_PASSWORD}\n"
        'C9_POSTGRES_DSN="$(read_local_dsn)"\n'
        "# API_KEY=\n"
    ), "connection.py": "create_connection(host=address, user=role, password=password)\n"})
    assert not run(repo, tmp_path / "absent").failures


def test_sample_csv_no_longer_skips_numeric_ids(repo, stl_dir, ids, stage_files):
    stage_files(repo, {"data/samples/lp_games.csv": f"a\n{ids['team']}\n{ids['game']}\n"})
    f = run(repo, stl_dir).failures
    assert [x for x in f if "tier" in x] == [
        "data/samples/lp_games.csv:2: tier N id (5 digits)",
        "data/samples/lp_games.csv:3: tier U id (UUID shape)",
    ]


@pytest.mark.parametrize(
    ("path", "staged", "line", "value", "kind"),
    [
        ("moved/notes\ncopy.txt", '\ufeff"game_id","handle"\r\n"fake-game","SyntheticHandle"\r\n',
         1, "SyntheticHandle", "dataset rows"),
        ("moved/facts.md", "```tsv\ngame_id\tmatch_id\nexample-game\texample-match\n```\n",
         2, "example-game", "dataset rows"),
        ("data/samples/ATTRIBUTION.md", "| Game_ID | Name |\n| --- | --- |\n| test-game | ExampleHandle |\n",
         3, "ExampleHandle", "dataset rows"),
        ("moved/export.txt", '[{"game_id":"made-up-game","handle":"AnotherFakeHandle"}]',
         1, "AnotherFakeHandle", "dataset rows"),
        ("moved/records.txt", '{"note":"synthetic"}\n{"game_id":42,"handle":"FakeHandle"}\n',
         2, "FakeHandle", "dataset rows"),
        ("moved/champions.txt", "champion_id,patch\n42,98.7\n",
         1, "98.7", "dataset rows"),
        ("moved/notes.md", "## Dataset export\n```csv\nname,alias\nMadeUpName,ExampleAlias\n```\n",
         3, "MadeUpName", "dataset rows"),
        ("moved/player-labels.txt", "name,team,role\nFakeLabel,ExampleTeam,top\n",
         1, "FakeLabel", "dataset rows"),
        ("moved/rows.yaml", "rows:\n  - game_id: 42\n    handle: PretendHandle\n",
         2, "PretendHandle", "dataset rows"),
        ("moved/notes.md", "```yaml\nrows:\n  - {game_id: 43, handle: TestHandle}\n```\n",
         3, "TestHandle", "dataset rows"),
        ("moved/yaml-copy.txt", "rows:\n  - game_id: 44\n    handle: ExampleLabel\n",
         2, "ExampleLabel", "dataset rows"),
        ("moved/snapshot.txt", '{"counts":{"grid":{"grid_games":73199}}}',
         1, "73199", "dataset counts"),
        ("moved/snapshot.json", '{"core_games":"15,373"}',
         1, "15,373", "dataset counts"),
        ("moved/snapshot.json", '{"core_games":15374.0}',
         1, "15374", "dataset counts"),
        ("moved/notes.md", "```json\n{\n  \"core_games\":84217\n}\n```\n",
         2, "84217", "dataset counts"),
        ("moved/notes.md", "| GRID | `grid_games` | 32,781 |\n",
         1, "32,781", "dataset counts"),
        ("moved/notes.md", "## Baseline\n| Measure | Value |\n| --- | --- |\n| Finished games | 81,629 |\n",
         4, "81,629", "dataset counts"),
        ("moved/notes.md", "| Measure | Rows |\n| --- | --- |\n| Finished games | 63,782 |\n",
         3, "63,782", "dataset counts"),
        ("moved/notes.md", "Baseline, as measured for GRID: 73,245 games.\n",
         1, "73,245", "dataset counts"),
        ("moved/notes.md", "### Validation\nThe `core_games` table contains 65,421 rows.\n",
         2, "65,421", "dataset counts"),
        ("moved/notes.md", "- `lp_games`: 61,957.\n",
         1, "61,957", "dataset counts"),
        ("moved/notes.md", "(derived report) `v_grid_games_clean` (13,579 games) is the usable subset.\n",
         1, "13,579", "dataset counts"),
        ("moved/notes.md", "<!-- counts:start -->\n- 12,437 games in scope.\n<!-- counts:end -->\n",
         2, "12,437", "dataset counts"),
    ],
)
def test_relocated_or_embedded_derivatives_fail_without_meta(repo, tmp_path, stage_files, path, staged, line, value, kind):
    stage_files(repo, {path: staged})
    clean = "Source attribution only. Schema: `game_id`, `handle`. No rows or outcomes.\n"
    (repo / path).write_text(clean)
    r = run(repo, tmp_path / "absent")
    assert r.skipped  # only the GRID token pass requires the local source
    assert r.failures == [f"{path}:{line}: tracked {kind}"]
    assert all(value not in msg for msg in r.failures + r.notes)
    stage_files(repo, {path: clean})
    assert not run(repo, tmp_path / "absent").failures


def test_safe_attribution_and_schema_documentation_pass(repo, stl_dir, stage_files):
    stage_files(repo, {
        "data/samples/ATTRIBUTION.md": "Source attribution: example.org (CC BY-SA 3.0).\n",
        "schema.json": '{"game_id":"string","handle":"string","grid_games":"integer"}',
        "aliases.txt": "name,alias\nExampleName,ExampleAlias\n",
        "guide.md": (
            "## Row counts\nUse the `v_row_counts` view to compute counts locally.\n"
            "Version 2 matches the current schema.\n"
            "The `core_games` table uses version 2.\n"
            "The `core_games` table has 2 primary keys.\n"
            "Use the side from `lp_games` (1 = example-side).\n"
            "Actual totals vary by source; count only validated games.\n"
            "| Table | Rows |\n| --- | --- |\n| `grid_games` | computed locally |\n"
            "```csv\nmatch_id,player_handle\n```\n"
            "GRID series IDs are 7 digits. A valid game has 10 players.\n"
        ),
    })
    assert not run(repo, stl_dir).failures


def test_uuid_prefix_does_not_absorb_real_id(repo, stl_dir, ids, stage_files):
    prefix = "aaaaaaaa-bbbb-cccc-dddd-eeee"
    stage_files(repo, {"p.md": f"x {prefix}{ids['game']} y\n"})
    assert any("p.md:1: tier U" in x for x in run(repo, stl_dir).failures)


def test_staged_content_is_checked_not_worktree(repo, stl_dir, ids, stage_files):
    stage_files(repo, {"w.md": f"id {ids['series']}\n"})
    (repo / "w.md").write_text("clean\n")
    assert any("w.md:1" in x for x in run(repo, stl_dir).failures)


# ---- samples checks ----

SPEC = TableSpec(
    "lp_games",
    (Column("game_id", "string", "id", nullable=False), Column("handle", "string", "person_handle")),
    ("game_id",),
)


GT_SPEC = TableSpec("gptilt_games", (Column("game_id", "string", "id", nullable=False),), ("game_id",))
PIN = "a" * 40


def specs_for(source):
    if source == "gptilt":
        return [GT_SPEC]
    if source != "leaguepedia":
        raise NotImplementedError
    return [SPEC]


def make_samples(repo, csv_text, processed, rows=None):
    (repo / "data" / "samples").mkdir(parents=True, exist_ok=True)
    (repo / "data" / "samples" / "lp_games.csv").write_text(csv_text)
    if rows is not None:
        write_table(SPEC, rows, processed / "leaguepedia")


def test_samples_ok(repo, tmp_path):
    proc = tmp_path / "processed"
    make_samples(repo, "game_id,handle\nG1,H1\nG2,\n", proc, [{"game_id": "G1", "handle": "H1"}, {"game_id": "G2"}, {"game_id": "G3"}])
    r = gitguard.check_samples(repo, proc, specs_for, None)
    assert not r.failures and not r.skipped


def test_samples_failures(repo, tmp_path):
    proc = tmp_path / "processed"
    make_samples(repo, "game_id,handle\nG1,Name (Real Person)\nG9,H\n", proc, [{"game_id": "G1", "handle": "Name (Real Person)"}])
    (repo / "data" / "samples" / "oe_games.csv").write_text("x\n")
    f = gitguard.check_samples(repo, proc, specs_for, None).failures
    assert any("oe_games.csv" in x and "allowed list" in x for x in f)
    assert any("person_handle" in x for x in f)
    assert not any("rows not in the processed table" in x for x in f)  # unpinned lp: DRIFT, not fatal


def test_samples_lp_row_mismatch_is_drift_not_failure(repo, tmp_path):
    proc = tmp_path / "processed"
    make_samples(repo, "game_id,handle\nG1,H\nG9,H\n", proc, [{"game_id": "G1", "handle": "H"}])
    r = gitguard.check_samples(repo, proc, specs_for, None, {"gptilt": PIN})
    assert not r.failures
    assert any(n.startswith("DRIFT samples:") and "1 rows" in n and "regenerate and review locally" in n for n in r.notes)


def _gptilt_sample(repo, proc, revision):
    (repo / "data" / "samples").mkdir(parents=True, exist_ok=True)
    (repo / "data" / "samples" / "gptilt_games.csv").write_text("game_id\nG1\nG9\n")
    write_table(GT_SPEC, [{"game_id": "G1"}], proc / "gptilt")
    (proc / "gptilt" / "_source.json").write_text(json.dumps({"revision": revision}))


def test_samples_gptilt_mismatch_fatal_at_pin_drift_otherwise(repo, tmp_path):
    proc = tmp_path / "processed"
    _gptilt_sample(repo, proc, PIN)
    f = gitguard.check_samples(repo, proc, specs_for, None, {"gptilt": PIN})
    assert any("1 rows not in the processed table" in x for x in f.failures)
    _gptilt_sample(repo, proc, "b" * 40)
    r = gitguard.check_samples(repo, proc, specs_for, None, {"gptilt": PIN})
    assert not r.failures and any(n.startswith("DRIFT samples:") for n in r.notes)


def test_samples_header_mismatch_and_skip(repo, tmp_path):
    proc = tmp_path / "processed"
    make_samples(repo, "game_id,other\nG1,H\n", proc)
    assert any("header differs" in x for x in gitguard.check_samples(repo, proc, specs_for, None).failures)
    make_samples(repo, "game_id,handle\nG1,H\n", proc)
    r = gitguard.check_samples(repo, proc, specs_for, None)
    assert r.skipped and not r.failures and any("SKIPPED" in n for n in r.notes)


def test_samples_tier_u(repo, tmp_path, stl_dir, ids):
    proc = tmp_path / "processed"
    make_samples(repo, f"game_id,handle\n{ids['game']},H\n", proc, [{"game_id": ids["game"], "handle": "H"}])
    f = gitguard.check_samples(repo, proc, specs_for, gitguard.load_guard_ids(stl_dir)).failures
    assert any("tier U" in x for x in f)


def test_samples_spec_not_implemented_fails(repo, tmp_path):
    make_samples(repo, "game_id\nG1\n", tmp_path / "p")
    f = gitguard.check_samples(repo, tmp_path / "p", lambda s: (_ for _ in ()).throw(NotImplementedError()), None).failures
    assert any("no TableSpec" in x for x in f)


# ---- real header set, list-valued columns, uncovered columns ----

def _id(n: int) -> str:
    return str(5 * 10**4 + n)


def test_real_header_set_and_list_valued_team_ids(repo, tmp_path, ids, stage_files):
    stl = tmp_path / "stl2"
    (stl / "meta").mkdir(parents=True)
    (stl / "lol").mkdir()
    u1, u2 = (str(uuid.UUID(int=(0xB0 << 100) | n)) for n in (1, 2))
    t = {k: _id(i) for i, k in enumerate(
        ["winner", "t1", "t2", "player", "latest", "tourn", "event", "only_a", "only_b", "team"], 1)}
    (stl / "lol" / "series.csv").write_text(f"series_id,file\n{ids['series']},x\n")
    (stl / "meta" / "games.csv").write_text(
        "game_id,series_id,winner_team_id,tournament_id,team1_id,team2_id\n"
        f"{u1},{ids['series']},{t['winner']},{t['tourn']},{t['t1']},{t['t2']}\n")
    (stl / "meta" / "rosters.csv").write_text(
        f"player_id,team_id,character_id,latest_team_id\n{t['player']},{t['team']},{u2},{t['latest']}\n")
    (stl / "meta" / "players.csv").write_text(
        f"player_id,handle,team_ids\n{t['player']},h,{t['only_a']};{t['only_b']}\n"
        f'{t["player"]},h2,"{t["only_a"]}, {t["t1"]}|{ids["short"]}"\n')
    (stl / "meta" / "tournaments.csv").write_text(f"event_tournament_id,name\n{t['event']},n\n")
    loaded = gitguard.load_guard_ids(stl)
    for k in ("winner", "t1", "t2", "player", "latest", "tourn", "event", "only_a", "only_b", "team"):
        assert t[k] in loaded.numeric, k
    assert {u1, u2} <= loaded.uuids and ids["series"] in loaded.series
    assert loaded.short_ids == 1 and not loaded.uncovered
    stage_files(repo, {"a.md": f"x {t['only_b']}\n", "b.md": f"y {t['only_a']}.\n"})
    f = gitguard.git_guard(repo, stl).failures
    assert sorted(x.split(":")[0] for x in f) == ["a.md", "b.md"]


def test_uncovered_id_like_columns_are_noted(repo, tmp_path, stage_files):
    stl = tmp_path / "stl3"
    (stl / "meta").mkdir(parents=True)
    u = str(uuid.UUID(int=(0xC0 << 100) | 7))
    (stl / "meta" / "x.csv").write_text(f"game_id,identity,blob\n{u},k,v\n{u},k,{u}\n")
    stage_files(repo, {"a.md": "x\n"})
    r = gitguard.git_guard(repo, stl)
    assert any("meta/x.csv:identity" in n for n in r.notes)
    assert any("meta/x.csv:blob" in n for n in r.notes)
    assert not any("meta/x.csv:game_id" in n for n in r.notes)

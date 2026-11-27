"""The local sample export takes only synthetic Parquet inputs in this test."""

import csv
import json
import os
import subprocess
import sys
from pathlib import Path

from c9data.registry import default_registry
from c9data.tables import write_table

REPO = Path(__file__).resolve().parents[2]


def test_sample_command_requires_local_inputs_and_writes_an_attributed_export(tmp_path):
    root = tmp_path / "data"
    out = root / "exports" / "samples"
    env = dict(os.environ, C9_DATA_DIR=str(root), STL_DATA_DIR=str(tmp_path / "no-grid"))

    def run():
        return subprocess.run(
            [sys.executable, str(REPO / "scripts" / "make_samples.py")], cwd=tmp_path,
            env=env, capture_output=True, text=True, check=False,
        )

    missing = run()
    assert missing.returncode == 1 and "none are shipped" in missing.stderr
    assert not out.exists()
    revision = "1" * 40
    metadata = {
        "leaguepedia": {"fetched_at": "2000-01-02T12:00:00Z"},
        "gptilt": {"downloaded_at": "2000-02-03T12:00:00Z", "revision": revision},
    }
    registry = default_registry()
    for source, record in metadata.items():
        dest = root / "processed" / source
        for spec in registry.specs(source):
            rows = [{"overview_page": f"synthetic_{i:03}"} for i in range(53, 0, -1)] if spec.name == "lp_tournaments" else []
            write_table(spec, rows, dest)
        (dest / "_source.json").write_text(json.dumps(record))
    result = run()
    assert result.returncode == 0, result.stderr
    assert len(list(out.glob("lp_*.csv"))) == 5
    assert len(list(out.glob("gptilt_*.csv"))) == 3
    with (out / "lp_tournaments.csv").open(newline="") as f:
        assert [r["overview_page"] for r in csv.DictReader(f)] == [f"synthetic_{i:03}" for i in range(1, 51)]
    notice = (out / "ATTRIBUTION.md").read_text()
    for credit in ("https://lol.fandom.com/", "gptilt/lol-esports-matches", "CC BY-SA 3.0", revision):
        assert credit in notice

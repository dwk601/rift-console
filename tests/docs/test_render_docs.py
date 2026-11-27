"""The docs command is reproducible from schemas alone."""

import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def test_data_dictionary_is_current_and_render_repairs_drift_without_data(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("render_docs_script", REPO / "scripts" / "render_docs.py")
    docs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(docs)
    data_root = tmp_path / "no-local-data"
    monkeypatch.setenv("C9_DATA_DIR", str(data_root))
    monkeypatch.setenv("STL_DATA_DIR", str(tmp_path / "no-grid-clone"))
    assert docs.main(["--check"]) == 0
    expected = docs.DICTIONARY.read_bytes()
    target = tmp_path / "data_dictionary.md"
    target.write_text("stale schema\n")
    monkeypatch.setattr(docs, "DICTIONARY", target)
    assert docs.main(["--check"]) == 1
    assert docs.main(["--render"]) == 0
    assert docs.main(["--check"]) == 0
    assert target.read_bytes() == expected
    assert not data_root.exists()

import argparse
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("build_image", ROOT / "scripts" / "build_image.py")
build_image = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_image)

SYNTHETIC_SECRETS = {
    "C9_BASIC_AUTH_PASSWORD": "synthetic-basic-password",
    "C9_HOSTED_POSTGRES_DSN": "synthetic-hosted-dsn",
}


@pytest.mark.parametrize(("feature_map", "expected"), [(False, "false"), (True, "true")])
def test_image_build_environment_passes_no_secrets_and_sets_the_feature_map_only_by_its_flag(
        monkeypatch, tmp_path, feature_map, expected):
    for name, value in {**SYNTHETIC_SECRETS, "VITE_DEMO_FEATURES": "true"}.items():
        monkeypatch.setenv(name, value)
    args = argparse.Namespace(go_cache=tmp_path / "go", npm_cache=tmp_path / "npm", feature_map=feature_map)
    env = build_image.build_environment(args, tmp_path)
    assert env["VITE_DEMO_FEATURES"] == expected
    assert not SYNTHETIC_SECRETS.keys() & env.keys()
    assert not set(SYNTHETIC_SECRETS.values()) & set(env.values())

"""Shared fixtures. Test ids are built at runtime so no id-shaped literal lives in a tracked file."""

from __future__ import annotations

import importlib.util
import subprocess
import uuid
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


class FakeClock:
    def __init__(self) -> None:
        self.t = 1000.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.t += s

    def advance(self, s: float) -> None:
        self.t += s


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


def synthetic_ids() -> dict[str, str]:
    """Invented ids: series (7 digits), team (5 digits), short (4 digits), game UUID."""
    return {
        "series": str(8 * 10**6 + 4321),
        "team": str(9 * 10**4 + 321),
        "short": str(7 * 10**3 + 12),
        "game": str(uuid.UUID(int=(0xA1B2C3D4 << 96) | 0x5)),
    }


def git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True)
    return r.stdout


@pytest.fixture
def ids() -> dict[str, str]:
    return synthetic_ids()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q")
    git(r, "config", "user.email", "t@example.invalid")
    git(r, "config", "user.name", "t")
    return r


def stage(repo: Path, files: dict[str, str | bytes]) -> None:
    for rel, content in files.items():
        f = repo / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(content if isinstance(content, bytes) else content.encode())
        git(repo, "add", "--", rel)


@pytest.fixture
def stage_files():
    return stage


@pytest.fixture
def stl_dir(tmp_path: Path, ids: dict[str, str]) -> Path:
    d = tmp_path / "stl"
    (d / "meta").mkdir(parents=True)
    (d / "lol").mkdir()
    (d / "lol" / "series.csv").write_text(f"series_id,file\n{ids['series']},x\n")
    (d / "meta" / "teams.csv").write_text(f"team_id,name\n{ids['team']},A\n{ids['short']},B\n")
    (d / "meta" / "games.csv").write_text(f"game_id,series_id\n{ids['game']},{ids['series']}\n")
    return d


@pytest.fixture(scope="session")
def validate_mod():
    spec = importlib.util.spec_from_file_location("validate_script", REPO / "scripts" / "validate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

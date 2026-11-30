"""Data-root and GRID-dir resolution with safety checks."""

from __future__ import annotations

import hashlib
import os
import subprocess
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
GRID_DIR_NAME = "stl-hackathon-2026-grid-starter"
# Paths below the data root that must be git-ignored when the root sits in a git tree.
IGNORE_PROBES = ("raw/x", "cache/x", "processed/x", "exports/x", "c9.duckdb")


class PathsError(RuntimeError):
    pass


@contextmanager
def atomic_output(
    path: Path,
    *,
    temp_base: tuple[Path, str] | None = None,
    cleanup_suffixes: tuple[str, ...] = (),
    cleanup: bool = True,
) -> Iterator[Path]:
    """Publish after the writer exits. The caller creates the parent and closes the writer."""
    parent, stem = temp_base if temp_base is not None else (path.parent, path.name)
    tmp = parent / f".{stem}.{uuid.uuid4().hex}.tmp"
    try:
        yield tmp
        os.replace(tmp, path)
    finally:
        if cleanup:
            tmp.unlink(missing_ok=True)
            for suffix in cleanup_suffixes:
                tmp.with_name(tmp.name + suffix).unlink(missing_ok=True)


def atomic_write_bytes(path: Path, data: bytes) -> None:
    with atomic_output(path) as tmp:
        tmp.write_bytes(data)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def dotenv_values(repo_root: Path) -> dict[str, str]:
    """Minimal KEY=VALUE parser for <repo>/.env (never printed)."""
    f = repo_root / ".env"
    out: dict[str, str] = {}
    if not f.is_file():
        return out
    for line in f.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip("'\"")
    return out


def setting(name: str, env: Mapping[str, str] | None = None, repo_root: Path | None = None) -> str | None:
    """Environment first, then <repo>/.env."""
    env = os.environ if env is None else env
    v = env.get(name)
    if v:
        return v
    return dotenv_values(repo_root or REPO_ROOT).get(name) or None


def _git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def _existing_ancestor(p: Path) -> Path:
    while not p.exists():
        p = p.parent
    return p if p.is_dir() else p.parent


def git_toplevel(p: Path) -> Path | None:
    r = _git(["rev-parse", "--show-toplevel"], _existing_ancestor(p))
    return Path(r.stdout.strip()).resolve() if r.returncode == 0 and r.stdout.strip() else None


def _is_within(child: Path, parent: Path) -> bool:
    return child == parent or parent in child.parents


@dataclass(frozen=True)
class Paths:
    repo_root: Path
    c9_data_dir: Path
    stl_data_dir: Path

    def raw(self, source: str) -> Path:
        return self.c9_data_dir / "raw" / source

    def cache(self, source: str) -> Path:
        return self.c9_data_dir / "cache" / source

    def processed(self, source: str) -> Path:
        return self.c9_data_dir / "processed" / source

    @property
    def processed_root(self) -> Path:
        return self.c9_data_dir / "processed"

    @property
    def manifest(self) -> Path:
        return self.c9_data_dir / "processed" / "manifest.json"

    @property
    def duckdb(self) -> Path:
        return self.c9_data_dir / "c9.duckdb"


def resolve_paths(env: Mapping[str, str] | None = None, repo_root: Path | None = None) -> Paths:
    """Resolve and validate the data root and GRID dir.

    Raises PathsError if the GRID dir is inside the worktree or inside the git
    tree holding C9_DATA_DIR, or if C9_DATA_DIR sits in a git tree that does
    not ignore it. Defaults: <repo>/data and <repo>/../<grid dir name>.
    """
    repo = (repo_root or REPO_ROOT).resolve()
    c9_raw = setting("C9_DATA_DIR", env, repo)
    stl_raw = setting("STL_DATA_DIR", env, repo)
    c9 = Path(c9_raw).expanduser() if c9_raw else repo / "data"
    stl = Path(stl_raw).expanduser() if stl_raw else repo.parent / GRID_DIR_NAME
    c9 = (repo / c9 if not c9.is_absolute() else c9).resolve()
    stl = (repo / stl if not stl.is_absolute() else stl).resolve()

    if _is_within(stl, repo):
        raise PathsError("STL_DATA_DIR must be outside the current worktree")
    tree = git_toplevel(c9)
    if tree is not None:
        if _is_within(stl, tree):
            raise PathsError("STL_DATA_DIR must be outside the git tree that holds C9_DATA_DIR")
        rel = c9.relative_to(tree)
        for probe in IGNORE_PROBES:
            target = (rel / probe).as_posix()
            if _git(["check-ignore", "-q", "--no-index", target], tree).returncode != 0:
                raise PathsError(f"C9_DATA_DIR is in a git tree that does not ignore {target!r}")
    return Paths(repo, c9, stl)

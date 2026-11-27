"""Sparse clone of the GRID starter repository (outside every project tree).

Only the files this pipeline needs are checked out: the markdown docs, ``lol/series.csv``,
``meta/*.csv`` and the feed file of each series whose ``event`` matches ``LCK - %``.
An existing clone is never narrowed: its current patterns are kept and extended.
"""

from __future__ import annotations

import csv
import subprocess
from collections.abc import Callable
from pathlib import Path

REPO_URL = "https://github.com/cloud9esports/stl-hackathon-2026-grid-starter.git"
BASE_PATTERNS = ("/*.md", "/.gitattributes", "/lol/series.csv", "/meta/*.csv")
EVENT_PREFIX = "LCK - "


class CloneError(RuntimeError):
    pass


Runner = Callable[[list[str], Path], subprocess.CompletedProcess]


def _run(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def _git(args: list[str], cwd: Path, run: Runner = _run, *, stdin: str | None = None) -> str:
    if stdin is None:
        r = run(args, cwd)
    else:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, input=stdin)
    if r.returncode != 0:
        raise CloneError(f"git {args[0]} failed: {r.stderr.strip()[:300]}")
    return r.stdout


def head(stl_dir: Path) -> str:
    return _git(["rev-parse", "HEAD"], stl_dir).strip()


def lck_series(stl_dir: Path) -> list[dict[str, str]]:
    """Rows of lol/series.csv whose event starts with 'LCK - ' (event LIKE 'LCK - %')."""
    f = stl_dir / "lol" / "series.csv"
    with f.open(newline="", encoding="utf-8") as fh:
        return [r for r in csv.DictReader(fh) if r["event"].startswith(EVENT_PREFIX)]


def feed_pattern(file_rel: str) -> str:
    return "/" + file_rel.lstrip("/")


def _sparse_enabled(stl_dir: Path) -> bool:
    r = _run(["config", "--get", "core.sparseCheckout"], stl_dir)
    return r.stdout.strip() == "true"


def _existing_patterns(stl_dir: Path) -> list[str]:
    r = _run(["config", "--get", "core.sparseCheckoutCone"], stl_dir)
    if r.stdout.strip() == "true":
        raise CloneError("clone uses cone-mode sparse checkout; refusing to convert it")
    out = _git(["sparse-checkout", "list"], stl_dir)
    return [ln for ln in out.splitlines() if ln.strip()]


def missing_feeds(stl_dir: Path, rows: list[dict[str, str]]) -> list[str]:
    return [r["file"] for r in rows if not (stl_dir / r["file"]).is_file()]


def ensure_clone(stl_dir: Path, *, offline: bool = False, url: str = REPO_URL, log: Callable[[str], None] = print) -> str:
    """Make sure the sparse clone exists with every LCK feed present; return HEAD (full sha)."""
    if not (stl_dir / ".git").exists():
        if offline:
            raise CloneError(f"--offline: GRID clone not found at {stl_dir}")
        if stl_dir.exists() and any(stl_dir.iterdir()):
            raise CloneError(f"{stl_dir} exists, is not empty and is not a git clone")
        stl_dir.parent.mkdir(parents=True, exist_ok=True)
        log("cloning GRID starter (sparse, blobless, depth 1)")
        r = subprocess.run(
            ["git", "clone", "--filter=blob:none", "--sparse", "--depth", "1", url, str(stl_dir)],
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            raise CloneError(f"git clone failed: {r.stderr.strip()[:300]}")
        _git(["sparse-checkout", "set", "--no-cone", "--stdin"], stl_dir, stdin="\n".join(BASE_PATTERNS) + "\n")
    sparse = _sparse_enabled(stl_dir)
    patterns = _existing_patterns(stl_dir) if sparse else []
    if sparse:
        wanted = list(dict.fromkeys([*patterns, *BASE_PATTERNS]))
        if not offline and wanted != patterns:
            _git(["sparse-checkout", "set", "--no-cone", "--stdin"], stl_dir, stdin="\n".join(wanted) + "\n")
    series = stl_dir / "lol" / "series.csv"
    if not series.is_file():
        raise CloneError("lol/series.csv missing after sparse checkout")
    rows = lck_series(stl_dir)
    if sparse and not offline:
        wanted = list(dict.fromkeys([*_existing_patterns(stl_dir), *(feed_pattern(r["file"]) for r in rows)]))
        _git(["sparse-checkout", "set", "--no-cone", "--stdin"], stl_dir, stdin="\n".join(wanted) + "\n")
    gone = missing_feeds(stl_dir, rows)
    if gone:
        raise CloneError(f"{len(gone)} LCK feed files missing from the clone" + (" (offline)" if offline else ""))
    return head(stl_dir)

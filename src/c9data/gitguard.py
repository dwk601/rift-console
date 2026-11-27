"""Reject tracked credentials and data artifacts; scan staged blobs for secrets, dataset rows, counts and GRID ids.

Structural checks run without local data. GRID-id tiers use $STL_DATA_DIR/lol/series.csv and meta/*.csv:
  U  UUID-shaped ids, every tracked file, no allow mechanism.
  S  7-digit series ids, bounded tokens (not adjacent to [0-9A-Za-z]).
  N  other numeric ids with >= 5 digits (team, player, tournament), bounded tokens.
Matched tokens are never printed, only path, line, tier and digit count.
"""

from __future__ import annotations

import csv
import json
import math
import os
import re
import subprocess
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from c9data import privacy
from c9data.tables import TableSpec, csv_cell

FORBIDDEN_EXT_RE = re.compile(r"\.(zst|jsonl|ndjson|parquet|sqlite|duckdb|csv|tsv)$", re.IGNORECASE)
GRID_DIR_NAME = "stl-hackathon-2026-grid-starter"
SAMPLES_DIR = "data/samples"
ATTRIBUTION_PATH = f"{SAMPLES_DIR}/ATTRIBUTION.md"
# Local --all checks still support the sample generator; this list grants no Git exemption.
SAMPLE_FILES = frozenset(
    {f"lp_{t}.csv" for t in ("tournaments", "matches", "games", "game_players", "draft_actions")}
    | {f"gptilt_{t}.csv" for t in ("tournaments", "matches", "games")}
    | {"ATTRIBUTION.md"}
)
SAMPLE_TABLE_SOURCE = {"lp": "leaguepedia", "gptilt": "gptilt"}
UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
# Overlapping search: a UUID-shaped prefix must not absorb a real id that starts inside it.
UUID_OVERLAP_RE = re.compile(r"(?=(" + UUID_RE.pattern + r"))")
NUM_TOKEN_RE = re.compile(r"(?<![0-9A-Za-z])[0-9]+(?![0-9A-Za-z])")
MIN_NUMERIC_DIGITS = 5
SERIES_DIGITS = 7
_SECRET_PATHS = {".env", ".pgpass", "pgpass.conf"}
_LITERAL_VALUE = r"""(?:"[^"\s${}][^"\r\n]*"|'[^'\s${}][^'\r\n]*'|[^\s"'`${}<>,]+)"""
_SECRET_ASSIGNMENT_RE = re.compile(
    r"^\s*(?:#\s*)?(?:export\s+|-\s+)?"
    r"(?:C9_BASIC_AUTH_PASSWORD|C9_(?:HOSTED_)?POSTGRES_DSN|POSTGRES_PASSWORD|PGPASSWORD|"
    r"(?:[A-Z0-9]+_)*(?:API_KEY|ACCESS_TOKEN|SECRET_KEY)|GITHUB_TOKEN|GH_TOKEN)"
    rf"\s*[:=]\s*{_LITERAL_VALUE}", re.I,
)
_PRIVATE_KEY_RE = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----")
_POSTGRES_URI_RE = re.compile(
    r"""postgres(?:ql)?://[^\s:/@'"<>]+:(?:%[0-9a-f]{2}|[^\s%/@'"`<>(){}\[\]\\$])+@"""
    r"""|postgres(?:ql)?://[^\s'"`<>]*[?&]password=[^\s'"`<>&$\{]+""", re.I,
)
_CONNINFO_KEY = rf"\b(?:host|hostaddr|port|dbname|user|service)[ \t]*=[ \t]*{_LITERAL_VALUE}"
_CONNINFO_PASSWORD = rf"\bpassword[ \t]*=[ \t]*{_LITERAL_VALUE}"
_CONNINFO_BETWEEN = rf"(?:[ \t]+[a-z_]+[ \t]*=[ \t]*{_LITERAL_VALUE})*[ \t]+"
_CONNINFO_RE = re.compile(
    rf"{_CONNINFO_KEY}{_CONNINFO_BETWEEN}{_CONNINFO_PASSWORD}|"
    rf"{_CONNINFO_PASSWORD}{_CONNINFO_BETWEEN}{_CONNINFO_KEY}", re.I,
)
# Only the byte-size field of a PyPI artifact can coincide with a numeric GRID ID.
_LOCK_ARTIFACT_RE = re.compile(
    r'\s*(?:sdist = )?\{ url = "https://files\.pythonhosted\.org/packages/[^"\s]+", '
    r'hash = "sha256:[a-f0-9]{64}", size = (?P<size>[0-9]+)(?:, upload-time = "[0-9TZ:.+-]+")? \},?\s*'
)


def index_files(repo: Path) -> dict[str, bytes]:
    r = subprocess.run(["git", "ls-files", "-z", "--stage"], cwd=repo, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("git ls-files failed")
    out = {}
    for rec in filter(None, r.stdout.split(b"\0")):
        meta, path = rec.split(b"\t", 1)
        mode, oid, stage = meta.split()
        if stage != b"0":
            raise RuntimeError("git index has unresolved entries")
        if mode != b"160000":  # skip submodules
            out[os.fsdecode(path)] = oid
    return out


def read_index_blobs(repo: Path, files: Mapping[str, bytes]) -> dict[str, bytes]:
    """Read staged objects by OID so filenames cannot change batch framing."""
    if not files:
        return {}
    req = b"\n".join(files.values()) + b"\n"
    r = subprocess.run(["git", "--no-replace-objects", "cat-file", "--batch"], cwd=repo, input=req, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("git cat-file failed")
    data, pos, out = r.stdout, 0, {}
    for path, oid in files.items():
        nl = data.find(b"\n", pos)
        header = data[pos:nl].split() if nl != -1 else []
        if len(header) != 3 or header[:2] != [oid, b"blob"]:
            raise RuntimeError("could not read a staged Git blob")
        end = nl + 1 + int(header[2])
        if data[end:end + 1] != b"\n":
            raise RuntimeError("incomplete staged Git blob")
        out[path] = data[nl + 1:end]
        pos = end + 1
    return out


def check_paths(files: Mapping[str, bytes]) -> list[str]:
    fails = []
    for p in files:
        if FORBIDDEN_EXT_RE.search(p):
            fails.append(f"tracked forbidden file type: {p}")
        if GRID_DIR_NAME in p:
            fails.append(f"tracked path inside the GRID dir name: {p}")
        if p.casefold().startswith("data/") and p != ATTRIBUTION_PATH:
            fails.append(f"tracked file under data/: {p}")
        name = Path(p).name.casefold()
        if name.replace("-", "_") == "row_counts.json":
            fails.append(f"tracked row-count snapshot: {p}")
        if name in _SECRET_PATHS or (name.startswith(".env.") and name != ".env.example") or name.endswith(".dsn"):
            fails.append(f"tracked credential file: {p}")
    return fails


@dataclass
class GuardIds:
    uuids: set[str] = field(default_factory=set)
    series: set[str] = field(default_factory=set)
    numeric: set[str] = field(default_factory=set)
    short_ids: int = 0
    other_shaped: int = 0
    uncovered: list[str] = field(default_factory=list)


_LIST_SPLIT_RE = re.compile(r"[^0-9A-Za-z-]+")


def _is_id_column(name: str) -> bool:
    """id, *_id, *_ids, *id, *ids (list-valued columns hold several ids per cell)."""
    n = name.strip().lower()
    if n in ("id", "ids"):
        return True
    return len(n) > 2 and n.endswith(("id", "ids")) and not n.endswith("valid")


def _classify(ids: GuardIds, column: str, value: str) -> None:
    if UUID_RE.fullmatch(value):
        ids.uuids.add(value.lower())
    elif value.isdigit():
        if len(value) < MIN_NUMERIC_DIGITS:
            ids.short_ids += 1
        elif len(value) == SERIES_DIGITS and "series" in column.lower():
            ids.series.add(value)
        else:
            ids.numeric.add(value)
    else:
        ids.other_shaped += 1


def load_guard_ids(stl_dir: Path) -> GuardIds | None:
    """Read id columns from series.csv and meta/*.csv; None when the meta dir is unavailable.

    List-valued cells are split on characters outside [0-9A-Za-z-] and each element is
    classified. Columns that look id-like (name contains "id", or a UUID-shaped value)
    but are not selected are listed in ``uncovered`` so the run can print them.
    """
    meta = stl_dir / "meta"
    files = sorted(meta.glob("*.csv")) if meta.is_dir() else []
    if not files:
        return None
    series_csv = stl_dir / "lol" / "series.csv"
    if series_csv.is_file():
        files.append(series_csv)
    ids = GuardIds()
    for f in files:
        label = f.relative_to(stl_dir).as_posix()
        with f.open(newline="", encoding="utf-8", errors="replace") as fh:
            reader = csv.DictReader(fh)
            names = list(reader.fieldnames or [])
            selected = [c for c in names if _is_id_column(c)]
            others = [c for c in names if c not in selected]
            suspicious = {c for c in others if "id" in c.lower()}
            for row in reader:
                for c in selected:
                    for v in _LIST_SPLIT_RE.split((row.get(c) or "").strip()):
                        if v:
                            _classify(ids, c, v)
                for c in others:
                    if c not in suspicious and UUID_RE.search(row.get(c) or ""):
                        suspicious.add(c)
        ids.uncovered += [f"{label}:{c}" for c in names if c in suspicious]
    return ids


@dataclass
class GuardResult:
    failures: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    skipped: bool = False

    def extend(self, other: GuardResult) -> None:
        self.failures += other.failures
        self.notes += other.notes
        self.skipped = self.skipped or other.skipped


def scan_text(
    path: str,
    text: str,
    ids: GuardIds,
    *,
    numeric: bool = True,
) -> list[str]:
    """Return failure lines for one file's text. Tokens are never printed."""
    fails: list[str] = []
    for lineno, line in enumerate(text.splitlines(), 1):
        for m in UUID_OVERLAP_RE.finditer(line):
            if m.group(1).lower() in ids.uuids:
                fails.append(f"{path}:{lineno}: tier U id (UUID shape)")
        if not numeric:
            continue
        lock_artifact = _LOCK_ARTIFACT_RE.fullmatch(line) if path == "uv.lock" else None
        for m in NUM_TOKEN_RE.finditer(line):
            if lock_artifact and m.span() == lock_artifact.span("size"):
                continue
            tok = m.group(0)
            tier = "S" if tok in ids.series else "N" if tok in ids.numeric else None
            if tier is not None:
                fails.append(f"{path}:{lineno}: tier {tier} id ({len(tok)} digits)")
    return fails


def scan_credentials(path: str, text: str) -> list[str]:
    """Report literal credentials without printing values."""
    fails = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if _POSTGRES_URI_RE.search(line) or _CONNINFO_RE.search(line):
            fails.append(f"{path}:{lineno}: tracked PostgreSQL DSN with password")
        elif _PRIVATE_KEY_RE.search(line) or _SECRET_ASSIGNMENT_RE.match(line):
            fails.append(f"{path}:{lineno}: tracked secret value")
    return fails


_TABLE_KEY = r"(?:grid|lp|gptilt|oe|cdragon|core)_[a-z0-9_]+"
_COUNT = r"[0-9]+(?:,[0-9]{3})*"
_COUNT_VALUE_RE = re.compile(rf"^[`*]*{_COUNT}(?!\d|[.,]\d)(?:$|[ `*/(%+.,);])")
_COUNT_KEY_RE = re.compile(rf"(?:{_TABLE_KEY}|orphan_pick_bans)", re.I)
_COUNT_SECTION_RE = re.compile(r"\b(?:baselines?|counts as measured|row counts|rows per table)\b", re.I)
_COUNT_ENTITIES = r"(?:rows|games|series|champions|tournaments|matches)"
_COUNT_PROSE_RE = re.compile(
    rf"(?<![\w.,/-])(?P<quantity>{_COUNT})[`*]*\s+{_COUNT_ENTITIES}\b"
    rf"|\b{_COUNT_ENTITIES}\s*:\s*[`*]*{_COUNT}(?![\w.]|,\d)", re.I,
)
_VERSION_PREFIX_RE = re.compile(r"\b(?:versions?|patch(?:es)?|releases?|revisions?)\s+[`*v]*$", re.I)
_TABLE_COUNT_PROSE_RE = re.compile(
    rf"\b{_COUNT_KEY_RE.pattern}[`*]*(?:\s+table)?\s*"
    r"(?::|=|—|–| -\s|\(|\b(?:has|contains|holds|reports|totals)\s+)\s*", re.I,
)
_PROSE_COUNT_VALUE_RE = re.compile(rf"^[`*]*{_COUNT}[`*]*(?:\s+{_COUNT_ENTITIES}\b|\s*(?:$|[.;,)](?!\d)))", re.I)
_JSON_COUNT_RE = re.compile(rf"[+-]?(?:{_COUNT}(?:\.[0-9]*)?|\.[0-9]+)(?:e[+-]?[0-9]+)?", re.I)
_GRID_SUMMARY_RE = re.compile(
    rf"\b(?:GRID:\s*{_COUNT}\s+(?:series|games)|GRID games [^:\n]+:\s*{_COUNT}\b"
    rf"|v_grid_games_clean`?\s*\({_COUNT}\s+games\))", re.I,
)
_COUNT_BLOCK_RE = re.compile(r"<!--\s*counts:(start|end)\s*-->", re.I)
_CODE_FENCE_RE = re.compile(r"^[ \t]*```([^`\r\n]*)\r?\n(.*?)^[ \t]*```[ \t]*\r?$", re.M | re.S)
_COUNT_UNITS = {"count", "counts", "rows", "row count", "measured"}
_ROW_KEYS = {"game_id", "match_id", "series_id", "tournament_id", "overview_page", "player_id", "team_id",
             "champion_id"}
_HANDLE_KEYS = {"handle", "player_handle", "summoner_name", "riot_id"}
_HEADER_CELL_RE = re.compile(r"[a-z][a-z0-9_]*")
_DATASET_CONTEXT_RE = re.compile(rf"\b{_TABLE_KEY}\b|(?<![a-z0-9])datasets?(?![a-z0-9])", re.I)
_SCHEMA_TYPES = {"str", "string", "text", "int", "integer", "float", "double", "number", "bool", "boolean",
                 "date", "datetime", "timestamp", "uuid", "array", "object", "null"}
_YAML_KEY = r"(?:[A-Za-z][A-Za-z0-9_]*|\"[A-Za-z][A-Za-z0-9_]*\"|'[A-Za-z][A-Za-z0-9_]*')"
_YAML_PAIR = rf"({_YAML_KEY}):(?:[ \t]+|$)"
_YAML_FIELD_RE = re.compile(rf"( *)(- +)?{_YAML_PAIR}(.*)")
_YAML_FLOW_RE = re.compile(r"\s*(?:-\s+)?\{(.*)\}\s*(?:#.*)?")
_YAML_FLOW_FIELD_RE = re.compile(rf"\s*{_YAML_PAIR}(\"[^\"]*\"|'[^']*'|[^,{{}}\[\]]+)(?:,|$)")
_YAML_SCALAR = {"true", "false", "yes", "no", "on", "off", "~", "|", ">"}
_MD_SEPARATOR_RE = re.compile(r":?-{3,}:?")
_MD_TABLE_RULE_RE = re.compile(r"\s*\|[|:\s-]+\|\s*")
_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+")
_PROSE_START_RE = re.compile(r"^(?:[>*+(`-]\s*)*[A-Za-z0-9]")


def _row_header(cells: list[str], dataset_context: bool) -> bool:
    names = {c.strip().lower() for c in cells}
    return (
        len(names) >= 2 and all(_HEADER_CELL_RE.fullmatch(c) for c in names)
        and (bool(names & (_ROW_KEYS | _HANDLE_KEYS))
             or ("name" in names and (dataset_context or {"team", "role"} <= names
                                      or {"league", "region"} <= names)))
    )


def _delimited_row_export(line: str, next_line: str, dataset_context: bool) -> bool:
    for delim in (",", "\t", ";"):
        if delim not in line or delim not in next_line:
            continue
        try:
            header, row = csv.reader([line, next_line], delimiter=delim, strict=True, skipinitialspace=True)
        except (csv.Error, ValueError):
            continue
        if _row_header(header, dataset_context) and len(row) == len(header) and any(row):
            return True
    return False


def _data_value(value: object) -> bool:
    if isinstance(value, str):
        return bool(value.strip()) and value.strip().casefold() not in _SCHEMA_TYPES
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _json_count(value: object) -> bool:
    if isinstance(value, str):
        return bool(_JSON_COUNT_RE.fullmatch(value.strip()))
    return _data_value(value)


def _json_derivatives(document: object, dataset_context: bool) -> set[str]:
    pending = [document]
    kinds = set()
    while pending:
        record = pending.pop()
        if isinstance(record, dict):
            if any(_COUNT_KEY_RE.fullmatch(k) and _json_count(v) for k, v in record.items()):
                kinds.add("dataset counts")
            if _row_header(list(record), dataset_context) and any(map(_data_value, record.values())):
                kinds.add("dataset rows")
            pending.extend(record.values())
        elif isinstance(record, list):
            pending.extend(record)
    return kinds


def _json_documents(text: str, dataset_context: bool) -> Iterator[tuple[int, set[str]]]:
    if text.lstrip().startswith(("{", "[")):
        try:
            document = json.loads(text)
        except (ValueError, RecursionError):
            pass
        else:
            yield text.count("\n", 0, len(text) - len(text.lstrip())) + 1, _json_derivatives(document, dataset_context)
            return
    for line, raw in enumerate(text.splitlines(), 1):
        if raw.lstrip().startswith(("{", "[")):
            try:
                document = json.loads(raw)
            except (ValueError, RecursionError):
                continue
            yield line, _json_derivatives(document, dataset_context)


def _yaml_rows(text: str, dataset_context: bool) -> Iterator[int]:
    """Find contiguous YAML scalar fields in block and single-line flow mappings."""
    fields: list[tuple[str, str]] = []
    start = indent = 0

    def row(pairs: list[tuple[str, str]]) -> bool:
        return _row_header([key.strip("\"'") for key, _ in pairs], dataset_context) and any(
            value.casefold() not in _YAML_SCALAR and _data_value(value.strip("\"'"))
            for _, raw in pairs if (value := raw.partition(" #")[0].strip())
        )

    for line, raw in enumerate(text.splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        field = _YAML_FIELD_RE.fullmatch(raw)
        if not field or field[2] or len(field[1]) != indent:
            if row(fields):
                yield start
            fields = []
        if field:
            padding, item, key, value = field.groups()
            if not fields:
                start, indent = line, len(padding) + len(item or "")
            fields.append((key, value))
        elif flow := _YAML_FLOW_RE.fullmatch(raw):
            pairs = []
            remainder = flow[1].rstrip()
            while pair := _YAML_FLOW_FIELD_RE.match(remainder):
                pairs.append(pair.groups())
                remainder = remainder[pair.end():]
            if not remainder and row(pairs):
                yield line
    if row(fields):
        yield start


def scan_derivatives(path: str, text: str) -> list[str]:
    """Recognize export shapes, including excerpts in docs, without echoing cells."""
    lines = text.splitlines()
    findings = {}

    def report(kind: str, line: int) -> None:
        findings[kind] = min(line, findings.get(kind, line))

    count_block = count_table = False
    count_section = dataset_section = row_width = 0
    path_context = bool(_DATASET_CONTEXT_RE.search(path))
    for i, raw in enumerate(lines):
        line = raw.strip()
        if marker := _COUNT_BLOCK_RE.fullmatch(line):
            count_block = marker[1].lower() == "start"
        if heading := _MD_HEADING_RE.match(line):
            depth = len(heading[1])
            if not count_section or depth <= count_section:
                count_section = depth if _COUNT_SECTION_RE.search(line) else 0
            if not dataset_section or depth <= dataset_section:
                dataset_section = depth if _DATASET_CONTEXT_RE.search(line) else 0
        dataset_context = path_context or bool(dataset_section)
        if line.startswith("|") and line.endswith("|"):
            cells = [c.strip().strip("`").strip() for c in line[1:-1].split("|")]
            if all(_MD_SEPARATOR_RE.fullmatch(c) for c in cells):
                continue
            if len(cells) == row_width and any(cells):
                report("dataset rows", i + 1)
            if (
                (count_block or count_section or count_table) and any(_COUNT_VALUE_RE.match(c) for c in cells[1:])
                or any(_COUNT_KEY_RE.fullmatch(key) and _COUNT_VALUE_RE.match(value)
                       for key, value in zip(cells, cells[1:]))
            ):
                report("dataset counts", i + 1)
            if i + 1 < len(lines) and _MD_TABLE_RULE_RE.fullmatch(lines[i + 1]):
                count_table = len(cells) > 1 and bool({c.lower() for c in cells[1:]} & _COUNT_UNITS)
                row_width = len(cells) if _row_header(cells, dataset_context) else 0
        else:
            count_table = False
            row_width = 0
            if _PROSE_START_RE.match(line) and (
                _GRID_SUMMARY_RE.search(line)
                or any(_PROSE_COUNT_VALUE_RE.match(line[m.end():]) for m in _TABLE_COUNT_PROSE_RE.finditer(line))
                or ((count_block or count_section or _COUNT_SECTION_RE.search(line)) and any(
                    m["quantity"] is None or not _VERSION_PREFIX_RE.search(line[:m.start()])
                    for m in _COUNT_PROSE_RE.finditer(line)
                ))
            ):
                report("dataset counts", i + 1)
        if "dataset rows" not in findings and i + 1 < len(lines) and _delimited_row_export(
            line, lines[i + 1], dataset_context,
        ):
            report("dataset rows", i + 1)
    for line, kinds in _json_documents(text, path_context):
        for kind in sorted(kinds):
            report(kind, line)
    if Path(path).suffix.lower() in (".yaml", ".yml", ".txt"):
        for line in _yaml_rows(text, path_context):
            report("dataset rows", line)
    for fence in _CODE_FENCE_RE.finditer(text):
        language = fence[1].strip().lower()
        offset = text.count("\n", 0, fence.start(2))
        if language in ("", "json", "jsonl", "ndjson"):
            for line, kinds in _json_documents(fence[2], path_context):
                for kind in sorted(kinds):
                    report(kind, offset + line)
        if language in ("", "yaml", "yml"):
            for line in _yaml_rows(fence[2], path_context):
                report("dataset rows", offset + line)
    return [f"{path}:{line}: tracked {kind}" for kind, line in findings.items()]


def content_guard(blobs: Mapping[str, bytes], stl_dir: Path) -> GuardResult:
    res = GuardResult()
    ids = load_guard_ids(stl_dir)
    for p, blob in blobs.items():
        text = blob.decode("utf-8-sig", errors="replace")
        res.failures += scan_derivatives(p, text)
        res.failures += scan_credentials(p, text)
        if ids is not None:
            res.failures += scan_text(p, text, ids)
    if ids is None:
        res.skipped = True
        res.notes.append("GRID ID CONTENT GUARD SKIPPED (GRID meta directory not found; other checks ran)")
        return res
    n_tokens = len(ids.uuids) + len(ids.series) + len(ids.numeric)
    res.notes.append(f"content guard: {len(blobs)} files, {n_tokens} ids loaded (tiers U/S/N)")
    res.notes.append(f"content guard NOT token-checked: {ids.short_ids} id values shorter than {MIN_NUMERIC_DIGITS} digits")
    for u in ids.uncovered:
        res.notes.append(f"content guard NOT checked: id-like column {u} (not selected as an id column)")
    if ids.other_shaped:
        res.notes.append(f"content guard NOT checked: {ids.other_shaped} id values with other shapes")
    return res


def git_guard(repo: Path, stl_dir: Path) -> GuardResult:
    try:
        files = index_files(repo)
        blobs = read_index_blobs(repo, files)
    except RuntimeError as exc:
        return GuardResult(failures=[str(exc)])
    res = GuardResult(failures=check_paths(files))
    res.extend(content_guard(blobs, stl_dir))
    return res


# ---- local sample checks (not Git exemptions) ----


def _pin_matches(source: str, pins: Mapping[str, str], processed_root: Path) -> bool:
    pin = pins.get(source)
    if pin is None:
        return False
    try:
        info = json.loads((processed_root / source / "_source.json").read_text())
    except (OSError, ValueError):
        return False
    return isinstance(info, dict) and info.get("revision") == pin


SpecsFor = Callable[[str], list[TableSpec]]


def check_samples(
    repo: Path,
    processed_root: Path,
    specs_for: SpecsFor,
    ids: GuardIds | None,
    pins: Mapping[str, str] | None = None,
) -> GuardResult:
    """Filename list, header vs TableSpec, row subset vs processed tables, handle and tier U checks.

    ``pins`` maps a source name to its pinned revision. The row-subset check is fatal only for a
    pinned source whose ``_source.json`` revision equals the pin; for every other source (unpinned
    Leaguepedia, or a pinned source at another revision) a mismatch is a DRIFT note, not a failure.
    """
    import pyarrow.parquet as pq

    pins = pins or {}

    res = GuardResult()
    d = repo / SAMPLES_DIR
    if not d.is_dir() or not any(d.iterdir()):
        res.notes.append("samples: none present")
        return res
    for f in sorted(d.iterdir()):
        if f.name not in SAMPLE_FILES:
            res.failures.append(f"samples: file not in the allowed list: {f.name}")
    spec_cache: dict[str, dict[str, TableSpec]] = {}
    skipped_subset = False
    for f in sorted(d.glob("*.csv")):
        if f.name not in SAMPLE_FILES:
            continue
        table = f.stem
        source = SAMPLE_TABLE_SOURCE[table.split("_", 1)[0]]
        if source not in spec_cache:
            try:
                spec_cache[source] = {s.name: s for s in specs_for(source)}
            except NotImplementedError:
                spec_cache[source] = {}
        spec = spec_cache[source].get(table)
        if spec is None:
            res.failures.append(f"samples: no TableSpec for {table} (cannot check header)")
            continue
        with f.open(newline="", encoding="utf-8") as fh:
            rows = list(csv.reader(fh))
        header, body = (rows[0] if rows else []), rows[1:]
        if header != spec.column_names:
            res.failures.append(f"samples: {f.name} header differs from TableSpec")
            continue
        handle_idx = [i for i, c in enumerate(header) if c in spec.columns_of_kind("person_handle")]
        for i, r in enumerate(body, 2):
            if privacy.parenthesised_names(r[j] for j in handle_idx):
                res.failures.append(f"samples: {f.name}:{i} person_handle cell looks like 'Handle (Name)'")
        if ids is None:
            res.notes.append("samples: tier U check not run (GRID meta unavailable)")
        else:
            res.failures += scan_text(f"{SAMPLES_DIR}/{f.name}", f.read_text(encoding="utf-8"), ids, numeric=False)
        pq_path = processed_root / source / f"{table}.parquet"
        if not pq_path.is_file():
            skipped_subset = True
            continue
        tbl = pq.read_table(pq_path).select(spec.column_names).to_pydict()
        have = {tuple(csv_cell(tbl[c][i]) for c in spec.column_names) for i in range(len(tbl[spec.column_names[0]]))}
        missing = sum(1 for r in body if tuple(r) not in have)
        if missing:
            msg = f"{f.name} has {missing} rows not in the processed table"
            if _pin_matches(source, pins, processed_root):
                res.failures.append(f"samples: {msg}")
            else:
                res.notes.append(f"DRIFT samples: {msg} (regenerate and review locally)")
    if skipped_subset:
        res.skipped = True
        res.notes.append("SAMPLE ROW-SUBSET CHECK SKIPPED (processed tables absent)")
    return res

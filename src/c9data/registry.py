"""Source registry: imports fixed module names, one validate/tables pair per source."""

from __future__ import annotations

import importlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from c9data.validation import SourceReport
from c9data.tables import TableSpec

SOURCES = ("grid", "leaguepedia", "gptilt", "oracles_elixir", "cdragon", "core")
_MODULES = {
    **{s: f"c9data.sources.{s}" for s in SOURCES if s != "core"},
    "core": "c9data.core",
}


@dataclass(frozen=True)
class Context:
    """What a validate() call may read: it must not write anything."""

    c9_data_dir: Path
    stl_data_dir: Path
    source: str

    @property
    def processed(self) -> Path:
        return self.c9_data_dir / "processed" / self.source


class Registry:
    """Maps source name -> validate(ctx) and specs() callables."""

    def __init__(
        self,
        validators: Mapping[str, Callable[[Context], SourceReport]],
        specs: Mapping[str, Callable[[], list[TableSpec]]] | None = None,
    ):
        self._validators = dict(validators)
        self._specs = dict(specs or {})

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self._validators)

    def validator(self, name: str) -> Callable[[Context], SourceReport]:
        return self._validators[name]

    def specs(self, name: str) -> list[TableSpec]:
        if name not in self._specs:
            raise NotImplementedError(f"no table specs registered for {name}")
        return self._specs[name]()


def default_registry() -> Registry:
    """Lazy registry over the fixed module names (stubs raise NotImplementedError)."""

    def validator(name: str) -> Callable[[Context], SourceReport]:
        return lambda ctx: importlib.import_module(f"{_MODULES[name]}.validate").validate(ctx)

    def specs(name: str) -> Callable[[], list[TableSpec]]:
        return lambda: importlib.import_module(f"{_MODULES[name]}.tables").specs()

    return Registry({s: validator(s) for s in SOURCES}, {s: specs(s) for s in SOURCES})

"""Configuration: a TOML file naming the read-only source folders and the data folder.

    data_dir = "./data"

    [[source]]
    name = "keygen"                    # short, stable id: part of every track id
    label = "Keygen & crack intros"
    path = "/music/Archival/chiptunes"
    kind = "keygen"                    # keygen | collection | renders
    # renders_of = "keygen"            # (kind = renders) the source these are recordings of
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

KINDS = {"keygen", "collection", "renders"}


@dataclass
class Source:
    name: str
    path: Path
    kind: str
    label: str = ""
    renders_of: str | None = None


@dataclass
class Config:
    data_dir: Path
    sources: list[Source] = field(default_factory=list)
    scan_threads: int = 16

    @property
    def db_path(self) -> Path:
        return self.data_dir / "catalog.db"

    def source(self, name: str) -> Source:
        return next(s for s in self.sources if s.name == name)


def load(path: str | os.PathLike | None = None) -> Config:
    path = Path(path or os.environ.get("CHIPSERVER_CONFIG", "chipserver.toml"))
    raw = tomllib.loads(path.read_text())
    base = path.parent
    data_dir = Path(os.environ.get("CHIPSERVER_DATA") or raw.get("data_dir", "data"))
    if not data_dir.is_absolute():
        data_dir = (base / data_dir).resolve()
    cfg = Config(data_dir=data_dir, scan_threads=int(raw.get("scan_threads", 16)))
    for s in raw.get("source", []):
        kind = s.get("kind", "collection")
        if kind not in KINDS:
            raise ValueError(f"source {s.get('name')!r}: kind must be one of {sorted(KINDS)}")
        cfg.sources.append(Source(name=s["name"], path=Path(s["path"]), kind=kind,
                                  label=s.get("label", s["name"]), renders_of=s.get("renders_of")))
    names = [s.name for s in cfg.sources]
    if len(set(names)) != len(names):
        raise ValueError("source names must be unique")
    return cfg

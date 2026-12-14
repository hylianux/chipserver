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
class User:
    name: str
    password: str       # plain: Subsonic token auth (md5(password + salt)) needs it server-side
    admin: bool = False


@dataclass
class Config:
    data_dir: Path
    sources: list[Source] = field(default_factory=list)
    scan_threads: int = 16
    host: str = "0.0.0.0"
    port: int = 4533
    open: bool = False                 # accept any user name and password (trusted LAN only)
    users: list[User] = field(default_factory=list)
    stream_format: str = "opus"        # opus | mp3 | flac | wav
    stream_bitrate: int = 192          # kbit/s for lossy formats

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
    srv = raw.get("server", {})
    cfg = Config(data_dir=data_dir, scan_threads=int(raw.get("scan_threads", 16)),
                 host=srv.get("host", "0.0.0.0"), port=int(os.environ.get("CHIPSERVER_PORT") or srv.get("port", 4533)),
                 open=bool(srv.get("open", False)), stream_format=srv.get("stream_format", "opus"),
                 stream_bitrate=int(srv.get("stream_bitrate", 192)))
    for u in raw.get("user", []):
        cfg.users.append(User(name=u["name"], password=str(u["password"]), admin=bool(u.get("admin", False))))
    if os.environ.get("CHIPSERVER_USER") and os.environ.get("CHIPSERVER_PASSWORD"):
        cfg.users.append(User(os.environ["CHIPSERVER_USER"], os.environ["CHIPSERVER_PASSWORD"], admin=True))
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

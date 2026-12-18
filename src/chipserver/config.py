"""Configuration: an optional TOML file. Without one the server keeps everything in ./data (or
$CHIPSERVER_DATA), and the admin, music folders and settings are all set in the web player.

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
    origin: str = "config"             # config: a [[source]] block; web: added in the web player


@dataclass
class User:
    name: str
    password: str       # plain: Subsonic token auth (md5(password + salt)) needs it server-side
    admin: bool = False


@dataclass
class SSO:
    """[sso] in the config: an OpenID Connect provider, e.g. authentik.

        [sso]
        name = "authentik"                       # the sign-in button says "Sign in with authentik"
        issuer = "https://auth.example.com/application/o/chipserver/"
        client_id = "…"
        client_secret = "…"                      # or CHIPSERVER_SSO_SECRET in the environment
        admin_group = "chipserver admins"        # members are admins here (optional)
        create_users = true                      # make an account on first sign-in
        local_login = true                       # false: only config-file users may use a password
        # public_url = "https://music.example.com"   # if the server can't tell its own address
    """
    issuer: str
    client_id: str
    client_secret: str = ""
    name: str = "SSO"
    admin_group: str | None = None
    groups_claim: str = "groups"
    create_users: bool = True
    local_login: bool = True
    public_url: str | None = None
    scopes: str = "openid profile email"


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
    cache_max_mb: int = 5000           # render cache size cap
    max_renders: int = 8               # renders running at once
    # playback kinds (gme, sid, midi) for which a matching recording beats our own emulation.
    # Default: MIDI only, since keygens played it through Windows' GS synth, which FluidSynth isn't.
    prefer_recordings: tuple[str, ...] = ("midi",)
    soundfont: str | None = None       # MIDI: GM soundfont (default: first one found in /usr/share)
    sidpcm: str | None = None          # SID: path to the sidpcm helper (default: on PATH or native/)
    hvlpcm: str | None = None          # AHX/HVL: path to the hvlpcm helper (same default)
    sc68pcm: str | None = None         # SC68: path to the sc68pcm helper (same default)
    depack: str | None = None          # packed/LHA modules: path to the depack helper (same default)
    sso: "SSO | None" = None           # [sso]: sign in through an OpenID Connect provider (authentik, …)
    config_path: Path | None = None    # the config file, if there is one
    locked: set = field(default_factory=set)   # settings the config file sets (read-only in the web player)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "catalog.db"

    def source(self, name: str) -> Source:
        return next(s for s in self.sources if s.name == name)


def settings_routes() -> tuple[str, ...]:
    from .settings import ROUTES
    return ROUTES


def load(path: str | os.PathLike | None = None) -> Config:
    explicit = path or os.environ.get("CHIPSERVER_CONFIG")
    path = Path(explicit or "chipserver.toml")
    if path.exists():
        raw = tomllib.loads(path.read_text())
    else:
        raw = {}                       # no config file: defaults, plus what's set in the web player
        if explicit:
            import logging
            logging.getLogger("chipserver").info("no config file at %s: using the defaults", path)
    base = path.parent
    data_dir = Path(os.environ.get("CHIPSERVER_DATA") or raw.get("data_dir", "data"))
    if not data_dir.is_absolute():
        data_dir = (base / data_dir).resolve()
    srv = raw.get("server", {})
    cfg = Config(data_dir=data_dir, scan_threads=int(raw.get("scan_threads", 16)),
                 host=srv.get("host", "0.0.0.0"), port=int(os.environ.get("CHIPSERVER_PORT") or srv.get("port", 4533)),
                 open=bool(srv.get("open", False)), stream_format=srv.get("stream_format", "opus"),
                 stream_bitrate=int(srv.get("stream_bitrate", 192)))
    rnd = raw.get("render", {})
    cfg.cache_max_mb = int(rnd.get("cache_max_mb", 5000))
    cfg.max_renders = int(rnd.get("max_renders", 8))
    pr = rnd.get("prefer_recordings", ["midi"])
    cfg.prefer_recordings = settings_routes() if pr is True else () if pr is False else tuple(pr)
    cfg.soundfont = rnd.get("soundfont")
    cfg.sidpcm = rnd.get("sidpcm")
    cfg.hvlpcm = rnd.get("hvlpcm")
    cfg.sc68pcm = rnd.get("sc68pcm")
    cfg.depack = rnd.get("depack")
    s = raw.get("sso")
    if s and s.get("issuer") and s.get("client_id"):
        cfg.sso = SSO(issuer=s["issuer"].rstrip("/") + "/", client_id=s["client_id"],
                      client_secret=os.environ.get("CHIPSERVER_SSO_SECRET") or s.get("client_secret", ""),
                      name=s.get("name", "SSO"), admin_group=s.get("admin_group"),
                      groups_claim=s.get("groups_claim", "groups"), create_users=bool(s.get("create_users", True)),
                      local_login=bool(s.get("local_login", True)), public_url=(s.get("public_url") or "").rstrip("/") or None,
                      scopes=s.get("scopes", "openid profile email"))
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
    cfg.config_path = path.resolve() if path.exists() else None
    from . import settings
    cfg.locked = settings.locked(raw)
    settings.apply(cfg, settings.read(cfg), skip=cfg.locked)
    load_web_sources(cfg)
    return cfg


def web_sources_path(cfg: Config) -> Path:
    return cfg.data_dir / "sources.json"


def read_web_sources(cfg: Config) -> list[dict]:
    """The folders added in the web player: data/sources.json (a file of its own, so adding a
    folder never waits for a scan that's writing the catalog)."""
    import json
    p = web_sources_path(cfg)
    if p.exists():
        return json.loads(p.read_text())
    import sqlite3                         # written to the catalog by the first version of this
    if not cfg.db_path.exists():
        return []
    con = sqlite3.connect(f"file:{cfg.db_path}?mode=ro", uri=True)
    try:
        rows = con.execute("SELECT name, label, path, kind, renders_of FROM sources ORDER BY added").fetchall()
    except sqlite3.OperationalError:
        rows = []
    finally:
        con.close()
    return [dict(name=n, label=l, path=p_, kind=k, renders_of=r) for n, l, p_, k, r in rows]


def write_web_sources(cfg: Config) -> None:
    import json
    p = web_sources_path(cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    rows = [dict(name=s.name, label=s.label, path=str(s.path), kind=s.kind, renders_of=s.renders_of)
            for s in cfg.sources if s.origin == "web"]
    tmp = p.with_suffix(".json.part")
    tmp.write_text(json.dumps(rows, indent=2) + "\n")
    os.replace(tmp, p)


def load_web_sources(cfg: Config) -> None:
    """Adds the folders added in the web player to cfg.sources, after the config file's; a name
    the config file already uses is skipped."""
    cfg.sources[:] = [s for s in cfg.sources if s.origin != "web"]
    taken = {s.name for s in cfg.sources}
    for r in read_web_sources(cfg):
        name, label, path, kind, renders_of = r["name"], r.get("label") or r["name"], r["path"], r.get("kind", "collection"), r.get("renders_of")
        if name not in taken and kind in KINDS:
            cfg.sources.append(Source(name=name, path=Path(path), kind=kind, label=label,
                                      renders_of=renders_of, origin="web"))

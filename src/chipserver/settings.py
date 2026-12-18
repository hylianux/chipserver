"""Settings changed in the web player (Admin → Settings), kept in data/settings.json.

The config file is optional. Whatever it does set wins: the web player shows those settings
read-only. Everything here takes effect at once, without a restart.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .config import SSO, Config

ROUTES = ("gme", "sid", "hvl", "sc68", "midi", "adplug", "asap", "v2m", "uade")
FORMATS = ("opus", "mp3", "flac", "wav")
SSO_FIELDS = ("name", "issuer", "client_id", "client_secret", "admin_group", "groups_claim",
              "create_users", "local_login", "public_url", "scopes")
# setting -> where it lives in the config file
FILE_KEYS = {
    "open": ("server", "open"), "stream_format": ("server", "stream_format"),
    "stream_bitrate": ("server", "stream_bitrate"), "scan_threads": (None, "scan_threads"),
    "max_renders": ("render", "max_renders"), "cache_max_mb": ("render", "cache_max_mb"),
    "prefer_recordings": ("render", "prefer_recordings"), "soundfont": ("render", "soundfont"),
    "sso": (None, "sso"),
}


def path(cfg: Config) -> Path:
    return cfg.data_dir / "settings.json"


def locked(raw: dict) -> set[str]:
    """The settings the config file sets (raw: the parsed TOML)."""
    out = set()
    for key, (section, name) in FILE_KEYS.items():
        if name in (raw.get(section, {}) if section else raw):
            out.add(key)
    return out


def read(cfg: Config) -> dict:
    p = path(cfg)
    return json.loads(p.read_text()) if p.exists() else {}


def current(cfg: Config) -> dict:
    """The settings as the web player shows them (never the SSO client secret itself)."""
    s = cfg.sso
    return {
        "open": cfg.open, "stream_format": cfg.stream_format, "stream_bitrate": cfg.stream_bitrate,
        "scan_threads": cfg.scan_threads, "max_renders": cfg.max_renders, "cache_max_mb": cfg.cache_max_mb,
        "prefer_recordings": list(cfg.prefer_recordings), "soundfont": cfg.soundfont or "",
        "sso": {"enabled": bool(s), "name": s.name if s else "authentik", "issuer": s.issuer if s else "",
                "client_id": s.client_id if s else "", "client_secret_set": bool(s and s.client_secret),
                "admin_group": (s.admin_group or "") if s else "", "groups_claim": s.groups_claim if s else "groups",
                "create_users": s.create_users if s else True, "local_login": s.local_login if s else True,
                "public_url": (s.public_url or "") if s else "", "scopes": s.scopes if s else "openid profile email"},
    }


def _int(v, name: str, lo: int, hi: int) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a whole number") from None
    if not lo <= n <= hi:
        raise ValueError(f"{name} must be between {lo} and {hi}")
    return n


def validate(new: dict, old: dict) -> dict:
    """Checks the settings sent by the web player; returns what to store. old: what's stored."""
    out = {}
    if "open" in new:
        out["open"] = bool(new["open"])
    if "stream_format" in new:
        if new["stream_format"] not in FORMATS:
            raise ValueError(f"Streaming format must be one of {', '.join(FORMATS)}")
        out["stream_format"] = new["stream_format"]
    if "stream_bitrate" in new:
        out["stream_bitrate"] = _int(new["stream_bitrate"], "Bitrate", 32, 512)
    if "scan_threads" in new:
        out["scan_threads"] = _int(new["scan_threads"], "Scan threads", 1, 128)
    if "max_renders" in new:
        out["max_renders"] = _int(new["max_renders"], "Renders at once", 1, 64)
    if "cache_max_mb" in new:
        out["cache_max_mb"] = _int(new["cache_max_mb"], "Cache size", 100, 10_000_000)
    if "prefer_recordings" in new:
        pr = new["prefer_recordings"] or []
        if not isinstance(pr, list) or any(r not in ROUTES for r in pr):
            raise ValueError(f"Recordings can be preferred for: {', '.join(ROUTES)}")
        out["prefer_recordings"] = [r for r in ROUTES if r in pr]
    if "soundfont" in new:
        sf = (new["soundfont"] or "").strip()
        if sf and not Path(sf).is_file():
            raise ValueError(f"There's no soundfont at {sf}")
        out["soundfont"] = sf or None
    if "sso" in new:
        s = new["sso"] or {}
        if not s.get("enabled"):
            out["sso"] = None
        else:
            issuer, client_id = (s.get("issuer") or "").strip(), (s.get("client_id") or "").strip()
            if not issuer.startswith(("https://", "http://")):
                raise ValueError("The SSO issuer must be an address starting with https://")
            if not client_id:
                raise ValueError("The SSO client ID is missing")
            secret = s.get("client_secret") or ((old.get("sso") or {}).get("client_secret", ""))
            public_url = (s.get("public_url") or "").strip()
            if public_url and not public_url.startswith(("https://", "http://")):
                raise ValueError("The public address must start with https:// or http://")
            out["sso"] = {"name": (s.get("name") or "SSO").strip()[:40], "issuer": issuer, "client_id": client_id,
                          "client_secret": secret, "admin_group": (s.get("admin_group") or "").strip(),
                          "groups_claim": (s.get("groups_claim") or "groups").strip(),
                          "create_users": bool(s.get("create_users", True)), "local_login": bool(s.get("local_login", True)),
                          "public_url": public_url, "scopes": (s.get("scopes") or "openid profile email").strip()}
    return out


def write(cfg: Config, values: dict) -> None:
    p = path(cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.part")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)   # may hold the SSO client secret
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(values, indent=2) + "\n")
    os.replace(tmp, p)


def apply(cfg: Config, values: dict, skip: set[str]) -> None:
    """Puts stored settings into cfg, except those the config file sets (skip)."""
    v = {k: x for k, x in values.items() if k not in skip}
    for key in ("open", "stream_format", "stream_bitrate", "scan_threads", "max_renders", "cache_max_mb", "soundfont"):
        if key in v:
            setattr(cfg, key, v[key])
    if "prefer_recordings" in v:
        cfg.prefer_recordings = tuple(v["prefer_recordings"])
    if "sso" in v:
        s = v["sso"]
        cfg.sso = None if not s else SSO(
            issuer=s["issuer"].rstrip("/") + "/", client_id=s["client_id"],
            client_secret=os.environ.get("CHIPSERVER_SSO_SECRET") or s.get("client_secret", ""),
            name=s.get("name") or "SSO", admin_group=s.get("admin_group") or None,
            groups_claim=s.get("groups_claim") or "groups", create_users=bool(s.get("create_users", True)),
            local_login=bool(s.get("local_login", True)), public_url=(s.get("public_url") or "").rstrip("/") or None,
            scopes=s.get("scopes") or "openid profile email")

"""Accounts and what they may do.

Two kinds of account:
- config: the config file's [[user]] blocks (and CHIPSERVER_USER). Always allowed everything their
  `admin` flag says; edited only in the file. They're how you get in the first time.
- web: made by an admin on the Users page, or on first sign-in through the SSO provider. Kept in the
  catalog's `users` table, with rights an admin can change:
      dl_original        download the original file (also needed to play modules in the browser)
      dl_rendered        download rendered audio (Opus/MP3/FLAC/WAV)
      public_playlists   make playlists public
      admin              manage folders, scans and users

App passwords: random secrets a user makes for apps that can't do SSO (Subsonic clients). An app
signed in with one is read-only: it can browse, stream, download within the user's rights and
count plays, but not change playlists, stars, ratings or anything an admin does.

Passwords and app passwords are stored as given: Subsonic's token login (md5(password + salt))
needs them on the server. Use passwords you don't use elsewhere.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass

from .config import Config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    name              TEXT PRIMARY KEY,
    password          TEXT,                 -- NULL for SSO accounts: they sign in at the provider
    admin             INTEGER NOT NULL DEFAULT 0,
    dl_original       INTEGER NOT NULL DEFAULT 1,
    dl_rendered       INTEGER NOT NULL DEFAULT 1,
    public_playlists  INTEGER NOT NULL DEFAULT 1,
    sso_subject       TEXT UNIQUE,          -- the provider's id for this person
    email             TEXT,
    session_key       TEXT NOT NULL,        -- part of every session signature; new key = signed out
    created           INTEGER NOT NULL,
    last_seen         INTEGER
);
CREATE TABLE IF NOT EXISTS app_passwords (
    id        TEXT PRIMARY KEY,
    user      TEXT NOT NULL REFERENCES users(name) ON DELETE CASCADE,
    label     TEXT NOT NULL,
    secret    TEXT NOT NULL,
    created   INTEGER NOT NULL,
    last_used INTEGER
);
CREATE INDEX IF NOT EXISTS app_passwords_user ON app_passwords(user);
"""

RIGHTS = ("dl_original", "dl_rendered", "public_playlists", "admin")
NAME_RE = re.compile(r"^[\w.@+-]{1,64}$")


@dataclass(frozen=True)
class Account:
    name: str
    password: str | None
    admin: bool
    dl_original: bool = True
    dl_rendered: bool = True
    public_playlists: bool = True
    origin: str = "web"                  # config | web | open
    sso: bool = False
    email: str | None = None
    session_key: str = ""
    created: int | None = None
    last_seen: int | None = None

    def public(self) -> dict:
        return {"name": self.name, "admin": self.admin, "dl_original": self.dl_original,
                "dl_rendered": self.dl_rendered, "public_playlists": self.public_playlists,
                "origin": self.origin, "sso": self.sso, "email": self.email,
                "has_password": bool(self.password), "created": self.created, "last_seen": self.last_seen}


class Who(str):
    """The signed-in user's name, as passed around the API, carrying the account and whether the
    request came through an app password (read-only)."""
    account: Account
    app: bool

    def __new__(cls, account: Account, app: bool = False):
        s = super().__new__(cls, account.name)
        s.account, s.app = account, app
        return s

    def may(self, right: str) -> bool:
        return bool(getattr(self.account, right))

    @property
    def can_write(self) -> bool:
        return not self.app


class UserError(ValueError):
    pass


class Users:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.lock = threading.Lock()
        self.config_accounts = {u.name: Account(u.name, u.password, u.admin, origin="config",
                                                session_key=u.password) for u in cfg.users}
        with self._con() as con:
            con.executescript(SCHEMA)

    def _con(self) -> sqlite3.Connection:
        self.cfg.db_path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.cfg.db_path, timeout=30)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        return con

    @staticmethod
    def _account(r) -> Account:
        return Account(r["name"], r["password"], bool(r["admin"]), bool(r["dl_original"]), bool(r["dl_rendered"]),
                       bool(r["public_playlists"]), "web", bool(r["sso_subject"]), r["email"], r["session_key"],
                       r["created"], r["last_seen"])

    # ---- lookups ------------------------------------------------------------------------

    def open_account(self, name: str = "guest") -> Account:
        return Account(name or "guest", None, True, origin="open")

    def get(self, name: str) -> Account | None:
        if name in self.config_accounts:
            return self.config_accounts[name]
        with self._con() as con:
            r = con.execute("SELECT * FROM users WHERE name = ?", (name,)).fetchone()
        return self._account(r) if r else None

    def all(self) -> list[Account]:
        with self._con() as con:
            rows = con.execute("SELECT * FROM users ORDER BY name COLLATE NOCASE").fetchall()
        web = [self._account(r) for r in rows if r["name"] not in self.config_accounts]
        return list(self.config_accounts.values()) + web

    def any_admin(self) -> bool:
        return any(a.admin for a in self.all())

    def _secrets(self, name: str) -> list[tuple[str | None, str]]:
        """(app password id or None for the account password, secret)"""
        a = self.get(name)
        if not a:
            return []
        out = [(None, a.password)] if a.password else []
        if a.origin == "web":
            with self._con() as con:
                out += [(r["id"], r["secret"]) for r in con.execute("SELECT id, secret FROM app_passwords WHERE user = ?", (name,))]
        return out

    def _who(self, name: str, app_id: str | None) -> Who:
        now = int(time.time())
        if self.get(name).origin == "web":
            with self.lock, self._con() as con:
                con.execute("UPDATE users SET last_seen = ? WHERE name = ?", (now, name))
                if app_id:
                    con.execute("UPDATE app_passwords SET last_used = ? WHERE id = ?", (now, app_id))
        return Who(self.get(name), app=app_id is not None)

    def check_password(self, name: str, password: str, apps: bool = True) -> Who | None:
        for app_id, secret in self._secrets(name):
            if (apps or app_id is None) and hmac.compare_digest(secret.encode(), password.encode()):
                return self._who(name, app_id)
        return None

    def check_token(self, name: str, salt: str, token: str) -> Who | None:
        for app_id, secret in self._secrets(name):
            if hmac.compare_digest(hashlib.md5((secret + salt).encode()).hexdigest(), token.lower()):
                return self._who(name, app_id)
        return None

    # ---- admin: accounts ----------------------------------------------------------------

    def create(self, name: str, password: str | None, admin: bool = False, dl_original: bool = True,
               dl_rendered: bool = True, public_playlists: bool = True, sso_subject: str | None = None,
               email: str | None = None) -> Account:
        name = (name or "").strip()
        if not NAME_RE.match(name):
            raise UserError("User names are 1–64 letters, digits or . _ - @ +")
        if self.get(name):
            raise UserError(f"There's already a user called {name}")
        if password is not None and len(password) < 8:
            raise UserError("Passwords need at least 8 characters")
        with self.lock, self._con() as con:
            con.execute("""INSERT INTO users (name, password, admin, dl_original, dl_rendered, public_playlists,
                           sso_subject, email, session_key, created) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                        (name, password, int(admin), int(dl_original), int(dl_rendered), int(public_playlists),
                         sso_subject, email, secrets.token_hex(16), int(time.time())))
        return self.get(name)

    def update(self, name: str, **changes) -> Account:
        a = self.get(name)
        if not a:
            raise UserError("No such user")
        if a.origin != "web":
            raise UserError("This user is set in the config file; change it there")
        sets = {k: int(bool(v)) for k, v in changes.items() if k in RIGHTS and v is not None}
        if "admin" in sets and not sets["admin"] and a.admin and not any(
                x.admin for x in self.all() if x.name != name):
            raise UserError("That would leave nobody who can manage the server")
        if changes.get("password"):
            if a.sso:
                raise UserError("This user signs in through the SSO provider")
            if len(changes["password"]) < 8:
                raise UserError("Passwords need at least 8 characters")
            sets["password"] = changes["password"]
            sets["session_key"] = secrets.token_hex(16)        # signs out other browsers
        if sets:
            with self.lock, self._con() as con:
                con.execute(f"UPDATE users SET {', '.join(f'{k} = ?' for k in sets)} WHERE name = ?",
                            (*sets.values(), name))
        return self.get(name)

    def delete(self, name: str) -> None:
        a = self.get(name)
        if not a:
            raise UserError("No such user")
        if a.origin != "web":
            raise UserError("This user is set in the config file; remove it there")
        if a.admin and not any(x.admin for x in self.all() if x.name != name):
            raise UserError("That would leave nobody who can manage the server")
        with self.lock, self._con() as con:
            con.execute("DELETE FROM app_passwords WHERE user = ?", (name,))
            con.execute("DELETE FROM users WHERE name = ?", (name,))

    # ---- app passwords ------------------------------------------------------------------

    def app_passwords(self, name: str) -> list[dict]:
        with self._con() as con:
            return [dict(id=r["id"], label=r["label"], created=r["created"], last_used=r["last_used"])
                    for r in con.execute("SELECT * FROM app_passwords WHERE user = ? ORDER BY created", (name,))]

    def create_app_password(self, name: str, label: str) -> str:
        a = self.get(name)
        if not a or a.origin != "web":
            raise UserError("App passwords are for users made here or through SSO, not the config file's")
        label = (label or "").strip()[:60] or "App"
        secret = "-".join(secrets.token_hex(3) for _ in range(4))     # e.g. 3f9a1c-77b2e0-…: easy to type on a TV
        with self.lock, self._con() as con:
            con.execute("INSERT INTO app_passwords (id, user, label, secret, created) VALUES (?,?,?,?,?)",
                        (secrets.token_hex(8), name, label, secret, int(time.time())))
        return secret

    def revoke_app_password(self, name: str, app_id: str) -> None:
        with self.lock, self._con() as con:
            con.execute("DELETE FROM app_passwords WHERE id = ? AND user = ?", (app_id, name))

    # ---- SSO ----------------------------------------------------------------------------

    def sso_account(self, subject: str, username: str, email: str | None, admin: bool | None,
                    create: bool) -> Account | None:
        """The account for someone the provider signed in: found by the provider's subject id;
        made on first sign-in when `create`. admin=None leaves the flag alone; True/False sets it
        (from the provider's groups)."""
        with self._con() as con:
            r = con.execute("SELECT name FROM users WHERE sso_subject = ?", (subject,)).fetchone()
        if r:
            a = self.get(r["name"])
        elif not create:
            return None
        else:
            base = re.sub(r"[^\w.@+-]", "_", username or (email or "").split("@")[0] or "user")[:56] or "user"
            name, n = base, 2
            while self.get(name):
                name, n = f"{base}{n}", n + 1
            a = self.create(name, None, admin=bool(admin), sso_subject=subject, email=email)
        changes = {}
        if admin is not None and a.admin != admin:
            changes["admin"] = int(admin)
        if email and email != a.email:
            changes["email"] = email
        if changes:
            with self.lock, self._con() as con:
                con.execute(f"UPDATE users SET {', '.join(f'{k} = ?' for k in changes)} WHERE name = ?",
                            (*changes.values(), a.name))
            a = self.get(a.name)
        return a


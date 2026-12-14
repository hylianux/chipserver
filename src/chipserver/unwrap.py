"""Music files inside a wrapper: a zip, an Amiga packer (XPK, PowerPacker, ...), an LHA archive, a
Mac AppleSingle/AppleDouble envelope. Old players opened these directly; here the scanner unwraps
them into a cache under the data folder (never next to the source file) and probes and plays the
copy.

    unwrap(data)             -> Unwrapped(data, layers, name) or None
    cached(data_dir, md5, …) -> path of the unwrapped copy, made if missing

Zip and AppleSingle are read here; packers and LHA go through native/depack (ancient + lhasa).
"""
from __future__ import annotations

import io
import os
import re
import struct
import subprocess
import zipfile
from dataclasses import dataclass, field

from . import tools

MAX_LAYERS = 3
MAX_SIZE = 64 << 20

# what is worth picking out of a zip with several members (anything else only if alone)
MUSIC_EXTS = {"mod", "xm", "s3m", "it", "mptm", "med", "mmd0", "mmd1", "mmd2", "mmd3", "669", "mtm", "stm",
              "okt", "far", "ult", "dbm", "digi", "ams", "dmf", "dsm", "mdl", "psm", "ptm", "j2b", "mo3",
              "umx", "sid", "ahx", "hvl", "sc68", "sndh", "ym", "mid", "nsf", "spc", "vgm", "vgz", "gbs",
              "ay", "sap", "kss", "hes", "mp3", "ogg", "flac", "wav"}

DEPACK: str | None = None     # [render] depack, else found on PATH / native/


@dataclass
class Unwrapped:
    data: bytes
    layers: list[str] = field(default_factory=list)   # outermost first: "zip", "XPK-NUKE: …", …
    name: str | None = None                           # the inner file's name, when a wrapper has one


def _ext(name: str | None) -> str:
    return name.rsplit(".", 1)[-1].lower() if name and "." in name else ""


def _zip(data: bytes):
    z = zipfile.ZipFile(io.BytesIO(data))
    files = [i for i in z.infolist() if not i.is_dir() and i.file_size <= MAX_SIZE
             and not i.filename.startswith("__MACOSX/")]
    music = [i for i in files if _ext(i.filename) in MUSIC_EXTS] or (files if len(files) == 1 else [])
    if not music:
        return None
    best = max(music, key=lambda i: i.file_size)
    return z.read(best), "zip", os.path.basename(best.filename)


def _applesingle(data: bytes):
    """AppleSingle (0x00051600) / AppleDouble (0x00051607): entry 1 is the data fork, 3 the name."""
    if len(data) < 26 or data[:4] not in (b"\x00\x05\x16\x00", b"\x00\x05\x16\x07"):
        return None
    (count,) = struct.unpack_from(">H", data, 24)
    fork = name = None
    for k in range(count):
        if 26 + 12 * (k + 1) > len(data):
            return None
        eid, off, length = struct.unpack_from(">III", data, 26 + 12 * k)
        if off + length > len(data):
            return None
        if eid == 1:
            fork = data[off:off + length]
        elif eid == 3:
            name = data[off:off + length].decode("mac_roman", "replace")
    if not fork:
        return None
    return fork, "AppleSingle" if data[3] == 0 else "AppleDouble", name


def _depack(data: bytes):
    tool = tools.find("depack", DEPACK)
    if not tool:
        return None
    out = subprocess.run([tool, "-"], input=data, capture_output=True, timeout=60)
    if out.returncode or not out.stdout:
        return None
    what = out.stderr.decode("utf-8", "replace").strip().splitlines()[:1] or ["packed"]
    name = None
    m = re.match(r"LHA -\w+-: (.*)", what[0])
    if m:
        what, name = ["LHA"], os.path.basename(m.group(1))
    return out.stdout, what[0], name


def unwrap(data: bytes) -> Unwrapped | None:
    """Peel wrappers off until the data is not wrapped any more; None if it was not wrapped."""
    result = Unwrapped(data)
    for _ in range(MAX_LAYERS):
        for fn in (_zip, _applesingle, _depack):
            try:
                got = fn(result.data)
            except (zipfile.BadZipFile, ValueError, OSError, subprocess.SubprocessError, struct.error):
                got = None
            if got:
                result.data, what, name = got
                result.layers.append(what)
                result.name = name or result.name
                break
        else:
            break
    return result if result.layers else None


def store(data_dir, md5: str, relpath: str, u: Unwrapped) -> str:
    """Write an unwrapped file to the cache, named after the inner file (or the file itself)."""
    folder = os.path.join(str(data_dir), "unwrapped", md5[:2], md5)
    name = re.sub(r"[^\w.\- ]+", "_", u.name or os.path.basename(relpath)).strip(". ") or "unwrapped"
    _makedirs(folder)
    for old in os.listdir(folder):
        if old != name:
            os.remove(os.path.join(folder, old))
    tmp = os.path.join(folder, f".{name}.part")
    with open(tmp, "wb") as f:
        f.write(u.data)
    os.chmod(tmp, 0o644)
    os.replace(tmp, os.path.join(folder, name))
    return os.path.join(folder, name)


def _makedirs(folder: str) -> None:
    """makedirs with explicit modes: libxmp briefly sets a 0177 umask while it depacks (for its
    temp files), and the scanner's threads can create folders inside that window."""
    missing = []
    while folder and not os.path.isdir(folder):
        missing.append(folder)
        folder = os.path.dirname(folder)
    for d in reversed(missing):
        os.makedirs(d, exist_ok=True)
        os.chmod(d, 0o755)


def cached(data_dir, md5: str, relpath: str, source_path: str) -> str | None:
    """Path of a file's unwrapped copy; remade from the source file if the cache lost it."""
    folder = os.path.join(str(data_dir), "unwrapped", md5[:2], md5)
    names = [n for n in os.listdir(folder) if not n.startswith(".")] if os.path.isdir(folder) else []
    if names:
        return os.path.join(folder, names[0])
    with open(source_path, "rb") as f:
        u = unwrap(f.read(MAX_SIZE))
    return store(data_dir, md5, relpath, u) if u else None

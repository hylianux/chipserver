"""Companion files: data a module keeps in a second file next to it.

StarTrekker 1.2/1.3 saved its "AM" synth instruments in `<module>.nt`, a file that starts with
"ST1.2 ModuleINFO" or "ST1.3 ModuleINFO". The Mod Archive renames these `<name>_nt.mod`.

- The scanner records a companion as decoder "companion" (no track of its own), and a module that
  has one as decoder "xmp" with extra.companion set: libopenmpt ignores external AM instruments,
  libxmp reads them when the companion sits next to the module as `<module>.nt`.
- `paired()` puts copies of both, under the names libxmp looks for, in data/companions/<md5>/
  and returns the module's path there. The source folder is never touched.
"""

from __future__ import annotations

import os
import re
import shutil

MAGICS = (b"ST1.2 ModuleINFO", b"ST1.3 ModuleINFO")


def is_companion(data: bytes) -> bool:
    return data[:16] in MAGICS


def has_instruments(data: bytes) -> bool:
    """True if the companion defines at least one AM synth instrument ("AM" block)."""
    return b"AM" in data[24:]


def modules_for(relpath: str) -> list[str]:
    """Where a companion's module may be: x.mod.nt -> x.mod; x_nt.mod -> x.mod; x.nt -> x.mod."""
    folder, name = os.path.split(relpath)
    out = []
    m = re.fullmatch(r"(.+)\.nt", name, re.I)
    if m:
        out += [m.group(1)] if "." in m.group(1) else [m.group(1) + ".mod", m.group(1) + ".MOD"]
    m = re.fullmatch(r"(.+)_nt(\.[^.]+)", name, re.I)
    if m:
        out.append(m.group(1) + m.group(2))
    return [os.path.join(folder, n) for n in out]


def companions_for(relpath: str) -> list[str]:
    """The names a module's companion may have, next to it."""
    folder, name = os.path.split(relpath)
    stem, ext = os.path.splitext(name)
    names = [name + ".nt", name + ".NT", stem + ".nt", stem + ".NT", f"{stem}_nt{ext}"]
    return [os.path.join(folder, n) for n in names]


def find_companion(module_path: str) -> str | None:
    """The companion file next to a module on disk, if there is one."""
    for p in companions_for(module_path):
        if os.path.isfile(p):
            with open(p, "rb") as f:
                if is_companion(f.read(16)):
                    return p
    return None


def paired(data_dir, md5: str, module_path: str, companion_path: str) -> str:
    """Copies of the module and its companion side by side (module.ext, module.ext.nt) in the
    cache; returns the module's path there."""
    folder = os.path.join(str(data_dir), "companions", md5[:2], md5)
    name = os.path.basename(module_path)
    mod, nt = os.path.join(folder, name), os.path.join(folder, name + ".nt")
    stale = not (os.path.isfile(mod) and os.path.isfile(nt)) or any(
        os.path.getmtime(s) > os.path.getmtime(d) for s, d in ((module_path, mod), (companion_path, nt)))
    if stale:
        for d in (os.path.dirname(os.path.dirname(folder)), os.path.dirname(folder), folder):
            os.makedirs(d, exist_ok=True)
            os.chmod(d, 0o755)          # libxmp may hold a 0177 umask in another thread
        for src, dst in ((module_path, mod), (companion_path, nt)):
            tmp = dst + ".part"
            shutil.copyfile(src, tmp)
            os.chmod(tmp, 0o644)
            os.replace(tmp, dst)
    return mod

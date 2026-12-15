"""Entry point of the bundled server (PyInstaller). The server runs some work in child processes
as `<python> -m chipserver.pcm ...`; frozen, <python> is this program, so handle that here."""

import runpy
import sys

if __name__ == "__main__":
    if sys.argv[1:2] == ["-m"] and len(sys.argv) > 2:
        module = sys.argv[2]
        sys.argv = [module] + sys.argv[3:]
        runpy.run_module(module, run_name="__main__", alter_sys=True)
    else:
        from chipserver.cli import main
        sys.exit(main())

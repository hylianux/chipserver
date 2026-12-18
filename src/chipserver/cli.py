"""chipserver command line: scan, classify, stats."""

from __future__ import annotations

import argparse
import json
import sys

from . import classify, config, db, scanner


def cmd_scan(cfg, args):
    exts = {e.strip().lower().lstrip(".") for e in args.ext.split(",")} if args.ext else None
    stats = scanner.scan(cfg, only=args.source or None, full=args.full, limit=args.limit, exts=exts,
                         failed=args.failed)
    print(json.dumps(stats, indent=2))
    if not args.no_classify:
        cmd_classify(cfg, args)


def cmd_classify(cfg, args):
    con = db.connect(cfg.db_path)
    print(json.dumps(classify.build(con, cfg)))


def cmd_stats(cfg, args):
    con = db.connect(cfg.db_path)
    q = lambda sql, *p: con.execute(sql, p).fetchall()
    print("files by source / decoder:")
    for r in q("SELECT source, decoder, COUNT(*) n, ROUND(SUM(size)/1e9,2) gb FROM files GROUP BY 1,2 ORDER BY 1, 3 DESC"):
        print(f"  {r['source']:12} {r['decoder']:8} {r['n']:7}  {r['gb']} GB")
    print("unreadable by extension:")
    for r in q("SELECT source, ext, COUNT(*) n FROM files WHERE decoder='none' GROUP BY 1,2 ORDER BY 3 DESC LIMIT 25"):
        print(f"  {r['source']:12} {r['ext']:8} {r['n']}")
    print("tracks by source / playback:")
    for r in q("SELECT source, playback, COUNT(*) n, SUM(dup_of IS NOT NULL) dups, SUM(duration_known=0) est, "
               "ROUND(SUM(CASE WHEN dup_of IS NULL THEN duration END)/3600) hours FROM tracks GROUP BY 1,2 ORDER BY 1, 3 DESC"):
        print(f"  {r['source']:12} {r['playback']:8} {r['n']:7}  dups {r['dups']:6}  estimated-length {r['est']:5}  {r['hours']} h")
    print("composer found (non-duplicate tracks):")
    for r in q("SELECT source, COALESCE(composer_from,'-') f, COUNT(*) n FROM tracks WHERE dup_of IS NULL GROUP BY 1,2 ORDER BY 1,3 DESC"):
        print(f"  {r['source']:12} {r['f']:12} {r['n']}")
    print("artists / albums shown:",
          q("SELECT COUNT(DISTINCT artist_id) a, COUNT(DISTINCT album_id) b FROM tracks WHERE dup_of IS NULL")[0][:])
    print("largest albums:")
    for r in q("SELECT album, COUNT(*) n FROM tracks WHERE dup_of IS NULL GROUP BY album_id ORDER BY 2 DESC LIMIT 8"):
        print(f"  {r['n']:6}  {r['album']}")


def cmd_sampler(cfg, args):
    from . import sampler
    print(sampler.build(cfg, owner=args.owner, walk=not args.no_walk))


def _exit_with_parent() -> None:
    """Run by the desktop app (CHIPSERVER_EXIT_WITH_PARENT=1): stop when the app is gone, even if
    it crashed or was killed and couldn't stop us itself."""
    import os
    import threading
    import time
    parent = os.getppid()

    def watch():
        while True:
            time.sleep(1)
            if os.getppid() != parent:
                os._exit(0)
    threading.Thread(target=watch, name="parent-watch", daemon=True).start()


def cmd_serve(cfg, args):
    import logging
    import os
    if os.environ.get("CHIPSERVER_EXIT_WITH_PARENT") == "1":
        _exit_with_parent()

    import uvicorn

    from .api.app import create_app
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    con = db.connect(cfg.db_path)
    if classify.outdated(con):
        logging.getLogger("chipserver").info("Sorting the catalog again for this version (no files are read)…")
        logging.getLogger("chipserver").info("Sorted: %s", classify.build(con, cfg))
    con.close()
    uvicorn.run(create_app(cfg), host=args.host or cfg.host, port=args.port or cfg.port,
                log_level="info", access_log=args.access_log, proxy_headers=True)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="chipserver")
    ap.add_argument("-c", "--config", help="TOML config (default: $CHIPSERVER_CONFIG or ./chipserver.toml)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="read new and changed files from the sources, then rebuild tracks")
    s.add_argument("source", nargs="*", help="only these sources (by name)")
    s.add_argument("--full", action="store_true", help="re-read every file, changed or not")
    s.add_argument("--ext", help="also re-read files with these extensions, e.g. ahx,hvl (after adding a decoder)")
    s.add_argument("--failed", action="store_true", help="also re-read the files no decoder could read last time")
    s.add_argument("--limit", type=int, help="read at most N files per source (testing)")
    s.add_argument("--no-classify", action="store_true")
    s.set_defaults(fn=cmd_scan)
    sub.add_parser("classify", help="rebuild tracks/artists/albums from the catalog (no file reads)").set_defaults(fn=cmd_classify)
    sub.add_parser("stats", help="catalog summary").set_defaults(fn=cmd_stats)
    s = sub.add_parser("sampler", help="make a 'Format sampler' playlist: one track per file extension")
    s.add_argument("--owner", help="user who owns the playlist (default: the first admin)")
    s.add_argument("--no-walk", action="store_true", help="skip counting every file in the sources")
    s.set_defaults(fn=cmd_sampler)
    s = sub.add_parser("serve", help="run the Subsonic API server")
    s.add_argument("--host")
    s.add_argument("--port", type=int)
    s.add_argument("--access-log", action="store_true")
    s.set_defaults(fn=cmd_serve)
    args = ap.parse_args(argv)
    cfg = config.load(args.config)
    args.fn(cfg, args)


if __name__ == "__main__":
    sys.exit(main())

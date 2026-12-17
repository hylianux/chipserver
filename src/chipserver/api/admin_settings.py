"""Admin → Settings: the server's settings, changed in the web player (see ..settings)."""

from __future__ import annotations

import logging

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .. import settings
from . import streaming

log = logging.getLogger("chipserver")


def routes(api, sessions) -> list:
    cfg = api.cfg

    def admin(request: Request):
        user = sessions.user(request)
        if not user:
            return JSONResponse({"error": "Not signed in"}, status_code=401)
        if not user.account.admin:
            return JSONResponse({"error": "Only admins can change settings"}, status_code=403)
        return None

    def state() -> dict:
        return {"settings": settings.current(cfg), "locked": sorted(cfg.locked),
                "config_file": str(cfg.config_path) if cfg.config_path else None,
                "data_dir": str(cfg.data_dir)}

    def apply_live():
        # what was read once at startup
        api.renderers = streaming.Renderers(cfg.sidpcm, cfg.soundfont, cfg.prefer_recordings, cfg.hvlpcm, cfg.sc68pcm)
        api.renders.max_bytes = cfg.cache_max_mb * 1024 * 1024
        if api.renders.max_jobs != cfg.max_renders:
            api.renders.max_jobs = cfg.max_renders
            api.renders._sem = None          # a new limit for renders started from now on
        api.cache.clear()

    async def get(request: Request) -> Response:
        if err := admin(request):
            return err
        return JSONResponse(state())

    async def save(request: Request) -> Response:
        if err := admin(request):
            return err
        try:
            new = await request.json()
        except ValueError:
            return JSONResponse({"error": "Send JSON"}, status_code=400)
        refused = sorted(k for k in new if k in cfg.locked)
        if refused:
            return JSONResponse({"error": f"Set in the config file, so it can't be changed here: {', '.join(refused)}"},
                                status_code=400)
        stored = settings.read(cfg)
        try:
            changes = settings.validate(new, stored)
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        stored.update(changes)
        if changes.get("open") is False and not api.users.any_admin():
            return JSONResponse({"error": "Make an admin account before turning off open mode"}, status_code=400)
        await run_in_threadpool(settings.write, cfg, stored)
        settings.apply(cfg, stored, skip=cfg.locked)
        apply_live()
        log.info("settings changed: %s", ", ".join(sorted(changes)))
        return JSONResponse(state())

    return [Route("/web/admin/settings", get), Route("/web/admin/settings", save, methods=["POST"])]

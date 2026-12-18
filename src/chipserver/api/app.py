"""The ASGI app: the Subsonic API under /rest, and the web player at /."""

from __future__ import annotations

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import FileResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from ..config import Config
from . import accounts, admin_settings, library, web
from .subsonic import Api, make_endpoint


class _Static(StaticFiles):
    """The player's own files: the browser checks for a newer copy on each load (a cheap 304 when
    nothing changed), so an update shows up without a hard refresh."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(cfg: Config) -> Starlette:
    api = Api(cfg)
    sessions = web.Sessions(cfg, api.users)
    endpoint = make_endpoint(api, sessions)
    login, logout, me, play, setup = web.routes(sessions, api)

    async def home(request):
        return FileResponse(web.STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    app = Starlette(
        routes=[
            Route("/rest/{method}", endpoint, methods=["GET", "POST", "HEAD"]),
            Route("/web/login", login, methods=["POST"]),
            Route("/web/logout", logout, methods=["POST"]),
            Route("/web/setup", setup, methods=["POST"]),
            Route("/web/me", me),
            Route("/web/play/{id}", play),
            *library.routes(api, sessions),
            *accounts.routes(api, sessions),
            *admin_settings.routes(api, sessions),
            Mount("/static", _Static(directory=web.STATIC), name="static"),
            Route("/", home),
        ],
        # browsers (Feishin's web build) call the API from other origins; they use u/t/s, never the
        # session cookie, which is SameSite=Strict
        middleware=[Middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"],
                               allow_headers=["*"], expose_headers=["Content-Length", "Content-Range", "X-Content-Duration"])],
    )
    app.state.api = api
    app.state.sessions = sessions
    return app

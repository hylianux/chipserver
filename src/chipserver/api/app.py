"""The ASGI app: the Subsonic API under /rest, and (milestone 4) the web player at /."""

from __future__ import annotations

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import HTMLResponse
from starlette.routing import Route

from .. import __version__
from ..config import Config
from .subsonic import Api, make_endpoint


def create_app(cfg: Config) -> Starlette:
    api = Api(cfg)
    endpoint = make_endpoint(api)

    async def home(request):
        return HTMLResponse(f"<!doctype html><title>chipserver</title><p>chipserver {__version__}: "
                            "add this address to a Subsonic client (Feishin, SOFA King). "
                            "The web player comes in a later version.</p>")

    app = Starlette(
        routes=[Route("/rest/{method}", endpoint, methods=["GET", "POST", "HEAD"]), Route("/", home)],
        # browsers (Feishin's web build, the coming web player) call the API from other origins
        middleware=[Middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"],
                               allow_headers=["*"], expose_headers=["Content-Length", "Content-Range", "X-Content-Duration"])],
    )
    app.state.api = api
    return app

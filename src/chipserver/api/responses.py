"""Subsonic response envelopes, in JSON or XML (the protocol's default)."""

from __future__ import annotations

import json
from xml.sax.saxutils import escape, quoteattr

from starlette.responses import Response

from .. import __version__

API_VERSION = "1.16.1"
SERVER_TYPE = "chipserver"

# Subsonic error codes
GENERIC, MISSING_PARAM, CLIENT_TOO_OLD, SERVER_TOO_OLD = 0, 10, 20, 30
WRONG_CREDENTIALS, TOKEN_NOT_SUPPORTED, AUTH_NOT_SUPPORTED, AUTH_CONFLICT, INVALID_API_KEY = 40, 41, 42, 43, 44
NOT_AUTHORIZED, NOT_FOUND = 50, 70


class ApiError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def envelope(status: str = "ok", **body) -> dict:
    return {"status": status, "version": API_VERSION, "type": SERVER_TYPE,
            "serverVersion": __version__, "openSubsonic": True, **body}


def _xml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def _xml(tag: str, obj) -> str:
    """dict -> element: scalars become attributes, dicts child elements, lists repeated children,
    and a "value" key the element's text."""
    if not isinstance(obj, dict):
        return f"<{tag}>{escape(_xml_value(obj))}</{tag}>"
    attrs, children, text = [], [], None
    for k, v in obj.items():
        if v is None:
            continue
        if k == "value" and not isinstance(v, (dict, list)):
            text = escape(_xml_value(v))
        elif isinstance(v, dict):
            children.append(_xml(k, v))
        elif isinstance(v, list):
            for item in v:
                children.append(_xml(k, item) if isinstance(item, dict) else f"<{k}>{escape(_xml_value(item))}</{k}>")
        else:
            attrs.append(f" {k}={quoteattr(_xml_value(v))}")
    inner = (text or "") + "".join(children)
    return f"<{tag}{''.join(attrs)}>{inner}</{tag}>" if inner else f"<{tag}{''.join(attrs)}/>"


def _strip_none(obj):
    if isinstance(obj, dict):
        return {k: _strip_none(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [_strip_none(x) for x in obj]
    return obj


def render(body: dict, fmt: str | None, callback: str | None = None) -> Response:
    if fmt in ("json", "jsonp"):
        text = json.dumps({"subsonic-response": _strip_none(body)}, ensure_ascii=False, separators=(",", ":"))
        if fmt == "jsonp" and callback:
            return Response(f"{callback}({text});", media_type="application/javascript")
        return Response(text, media_type="application/json")
    xml = _xml("subsonic-response", {"xmlns": "http://subsonic.org/restapi", **body})
    return Response('<?xml version="1.0" encoding="UTF-8"?>' + xml, media_type="application/xml")


def ok(fmt: str | None, callback: str | None = None, **payload) -> Response:
    return render(envelope(**payload), fmt, callback)


def error(fmt: str | None, code: int, message: str, callback: str | None = None) -> Response:
    return render(envelope("failed", error={"code": code, "message": message}), fmt, callback)

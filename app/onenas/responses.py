"""While testing, check each API reply against its declared shape (schemas.ROUTES).

Turned on by ONENAS_CHECK_RESPONSES=1 (the tests and the local browser checks set it); off on the
NAS, where it would only cost time. A reply with a missing, extra or wrongly typed field is
recorded in MISMATCHES, and the tests fail on it.
"""
import logging
import os
from typing import Any

from pydantic import ConfigDict, TypeAdapter, ValidationError

from . import schemas

log = logging.getLogger("onenas.responses")
MISMATCHES: list[str] = []
CHECKED: set[tuple[str, str]] = set()     # which declared routes a reply was checked for
ON = os.environ.get("ONENAS_CHECK_RESPONSES") == "1"

# Every TypedDict in schemas is exact: no field it doesn't name, and no "1" where a number belongs.
for _v in vars(schemas).values():
    if isinstance(_v, type) and hasattr(_v, "__annotations__") and hasattr(_v, "__total__"):
        _v.__pydantic_config__ = ConfigDict(extra="forbid", strict=True)  # type: ignore[attr-defined]

_ADAPTERS: dict[tuple[str, str], TypeAdapter[Any]] = {}


def _adapter(key: tuple[str, str]) -> TypeAdapter[Any] | None:
    t = schemas.ROUTES.get(key)
    if t is None:
        return None
    if key not in _ADAPTERS:
        _ADAPTERS[key] = TypeAdapter(t)
    return _ADAPTERS[key]


def check(method: str, route_path: str, body: bytes) -> None:
    ad = _adapter((method, route_path))
    if ad is None:
        return
    CHECKED.add((method, route_path))
    try:
        ad.validate_json(body)
    except ValidationError as e:
        bad = "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors()[:8])
        msg = f"{method} {route_path} doesn't match schemas.ROUTES: {bad}"
        MISMATCHES.append(msg)
        log.error(msg)


class CheckResponses:
    """ASGI middleware: hands each JSON reply of a declared route to check()."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start: dict[str, Any] = {}
        chunks: list[bytes] = []

        async def capture(message: dict) -> None:
            if message["type"] == "http.response.start":
                start.update(message)
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))
            await send(message)

        await self.app(scope, receive, capture)
        route = scope.get("route")
        headers = dict(start.get("headers") or [])
        if route is not None and start.get("status") == 200 and headers.get(b"content-type", b"").startswith(b"application/json"):
            check(scope["method"], getattr(route, "path", ""), b"".join(chunks))


def _all_routes(routes: Any) -> Any:
    for r in routes:
        inner = getattr(r, "original_router", None)          # an included router (no prefixes here)
        if inner is not None:
            yield from _all_routes(inner.routes)
        else:
            yield r


def routes_missing(app: Any) -> list[str]:
    """Entries in schemas.ROUTES that match no route of the app (a typo, or a route that moved)."""
    have = {(m, r.path) for r in _all_routes(app.routes) for m in (getattr(r, "methods", None) or ())}
    return [f"{m} {p}" for m, p in schemas.ROUTES if (m, p) not in have]




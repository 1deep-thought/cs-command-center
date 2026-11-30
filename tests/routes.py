"""Every API route of the app, however it was registered.

Older FastAPI copies an included router's routes into `app.routes`; newer FastAPI keeps the
router itself there and resolves it on request. The guard tests must see the routes either way.
"""

from collections.abc import Iterable, Iterator

from fastapi.routing import APIRoute


def api_routes(routes: Iterable[object]) -> Iterator[APIRoute]:
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
            continue
        included = getattr(route, "original_router", None)  # an included router, kept whole
        if included is not None:
            prefix = getattr(getattr(route, "include_context", None), "prefix", "")
            # Our routers carry their own prefix; one added at include time would not be in
            # route.path, so refuse to guess rather than check the wrong paths.
            assert not prefix, f"router included with prefix {prefix!r}: teach tests/routes.py about it"
            yield from api_routes(included.routes)

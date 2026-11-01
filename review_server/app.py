"""Application factory. `uvicorn review_server.app:app` builds the app lazily from the environment."""
from __future__ import annotations

import logging
from typing import Optional

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.routing import APIRoute
from starlette.staticfiles import StaticFiles

from review_server import db, errors, packages, routes_admin, routes_annotate, routes_auth, routes_data, routes_explore, routes_home, routes_photosearch, routes_tree, security
from review_server.config import Settings
from review_server.middleware import Guard

FALLBACK_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Museum photo review</title></head>
<body><p><strong>Private museum collection - do not share outside the team.</strong></p>
<h1>Museum photo review</h1><p>The server is running, but the web interface is not installed.</p></body></html>
"""


def _add_head(routes):
    """HEAD for every GET route (monitors, curl -I): same handler and auth; the server drops the body.
    Included routers are wrapped in newer FastAPI versions, so recurse into original_router."""
    for r in routes:
        if hasattr(r, "original_router"):
            _add_head(r.original_router.routes)
        elif isinstance(r, APIRoute) and "GET" in r.methods:
            r.methods.add("HEAD")


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.validate()
    app = FastAPI(title="Museum review", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.db_path = db.init_db(settings.data_dir)
    packages.sweep_stale(settings.data_dir)  # leftovers of an import that was killed
    app.state.hasher = security.Hasher(settings)
    logging.getLogger("review_server").setLevel(logging.INFO)

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    app.include_router(routes_auth.router)
    app.include_router(routes_data.router)
    app.include_router(routes_explore.router)
    app.include_router(routes_tree.router)
    app.include_router(routes_tree.admin_router)
    app.include_router(routes_photosearch.router)
    app.include_router(routes_photosearch.admin_router)
    app.include_router(routes_admin.router)
    app.include_router(routes_home.router)
    app.include_router(routes_home.admin_router)
    app.include_router(routes_annotate.router)
    app.include_router(routes_annotate.admin_router)
    errors.install(app)

    static = settings.static_dir
    if static and (static / "index.html").is_file():
        app.mount("/", StaticFiles(directory=str(static), html=True), name="static")
    else:
        @app.get("/", include_in_schema=False)
        def fallback():
            return HTMLResponse(FALLBACK_HTML)
    _add_head(app.routes)
    app.add_middleware(Guard, settings=settings)
    return app


def __getattr__(name):  # `app = create_app()` for uvicorn, built on first access so importing the module has no side effects
    if name == "app":
        global _app
        try:
            return _app
        except NameError:
            _app = create_app()
            return _app
    raise AttributeError(name)

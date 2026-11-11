"""The old page addresses. The site is one React app under /app/; every address the plain-HTML pages used to answer now redirects to the matching screen,
keeping the query parameters that still mean something (review.html?task=label&item=X -> /app/review/label?item=X, annotate.html?set=groups&img=X, photo.html?id=X, ...).
A fragment (help.html#photosearch, annotate.html#set=pilot&img=X) is kept by the browser itself, because the redirect carries none. Nothing else of the old pages remains:
/api, /media and /healthz are untouched. Mirrors webapp/src/logic/nav.ts `appHref` (the front end uses that one for links built from old hrefs)."""
from __future__ import annotations

from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse

BASE = "/app"
# page name -> (route under /app, query keys to keep)
SIMPLE = {
    "home": ("/", ()), "index": ("/", ()), "login": ("/login", ("next",)), "password": ("/password", ("next",)), "help": ("/help", ()),
    "browse": ("/browse", ("q", "album", "cat", "person", "has", "view", "page")), "graph": ("/graph", ("center", "depth", "album", "min", "show")),
    "hierarchy": ("/family/hierarchy", ("level", "album", "person", "image", "nofolder", "unnamed")), "picturetree": ("/family/picture", ("root", "branches", "sub", "depth", "min", "rejected")),
    "family": ("/family/tree", ("root", "depth", "show", "person")), "team": ("/team", ()), "admin": ("/admin", ()), "photosearch": ("/findfaces", ()),
}
PAGES = tuple(sorted(set(SIMPLE) | {"review", "photo", "annotate"}))


def _only(q, keys):
    return [(k, v) for k, v in q if k in keys]


def _qs(pairs):
    return ("?" + urlencode(pairs)) if pairs else ""


def _inside(path):
    """The in-app path of a safe same-site `next` target, else '' (old classic addresses are translated; anything unsafe is dropped)."""
    if not path or len(path) > 300 or path[0] != "/" or path[1:2] in ("/", "\\") or any(ord(c) < 32 or c in "\\" for c in path):
        return ""
    u = urlsplit(path)
    name = u.path[1:-5] if u.path.endswith(".html") else None
    if name in PAGES:
        t = target(name, u.query)
        return t[len(BASE):] or "/" if t.startswith(BASE) else ""
    return path if u.path.startswith("/") and not u.path.startswith("/api/") else ""


def target(name: str, query: str = "") -> str:
    """The /app address for the old page `name` (without .html) and its query string."""
    q = parse_qsl(query, keep_blank_values=False)
    d = dict(q)
    if name == "review":
        task = d.get("task", "") if d.get("task", "") in ("pair", "label", "dup", "alias") else "pair"
        return BASE + "/review/" + task + _qs(_only(q, ("item",)))
    if name == "photo":
        return BASE + "/photo/" + quote(d.get("id", ""), safe="") + _qs(_only(q, ("back",)))
    if name == "annotate":
        return BASE + "/annotate" + _qs(_only(q, ("set", "img")))
    route, keep = SIMPLE[name]
    pairs = _only(q, keep)
    if name in ("login", "password"):
        pairs = [(k, _inside(v) or "/") for k, v in pairs if _inside(v) and _inside(v) != "/"]
    return BASE + route + _qs(pairs)


def install(app: FastAPI) -> None:
    """Redirect `/` and every old `*.html` page to its screen (temporary redirects: bookmarks keep working, and nothing is cached for good)."""
    def make(name):
        def go(request: Request):
            return RedirectResponse(target(name, request.url.query), status_code=307)
        go.__name__ = "legacy_" + name
        return go

    for name in PAGES:
        app.add_api_route("/%s.html" % name, make(name), methods=["GET"], include_in_schema=False)

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse(BASE + "/", status_code=307)

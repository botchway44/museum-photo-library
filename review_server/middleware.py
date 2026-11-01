"""One ASGI middleware: cross-origin guard, request size limits, security headers."""
from __future__ import annotations

from urllib.parse import urlsplit

from review_server.errors import BodyTooLarge, error_response

CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; "
       "form-action 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'")
PACKAGE_PATH = "/api/admin/package"
PHOTO_SEARCH_PATH = "/api/photo-search"      # one raw image body, capped by settings.photo_search_max_bytes
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class Guard:
    def __init__(self, app, settings):
        self.app = app
        self.s = settings
        self.headers = [
            (b"content-security-policy", CSP.encode()),
            (b"x-content-type-options", b"nosniff"),
            (b"referrer-policy", b"no-referrer"),
            (b"x-frame-options", b"DENY"),
            (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=(), usb=()"),
            (b"cross-origin-opener-policy", b"same-origin"),
            (b"cross-origin-resource-policy", b"same-origin"),
        ]
        if settings.prod:
            self.headers.append((b"strict-transport-security", b"max-age=31536000; includeSubDomains"))

    def _origin_ok(self, scope, hdrs):
        origin = hdrs.get(b"origin")
        sfs = hdrs.get(b"sec-fetch-site")
        if sfs is not None and sfs.decode("latin-1") == "cross-site":
            return False
        if origin is None:
            return True  # non-browser client; state-changing authenticated routes still need the CSRF header
        o = origin.decode("latin-1").rstrip("/")
        if o in self.s.allowed_origins:
            return True
        parts = urlsplit(o)
        host = (hdrs.get(b"host") or b"").decode("latin-1").lower()
        if parts.scheme not in ("http", "https") or not parts.netloc or parts.netloc.lower() != host:
            return False
        return not (self.s.prod and parts.scheme != "https")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        guarded = path.startswith("/api/") or path.startswith("/media/")
        extra = self.headers

        async def send2(message):
            if message["type"] == "http.response.start":
                hs = list(message.get("headers", []))
                names = {k.lower() for k, _ in hs}
                for k, v in extra:
                    if k not in names:
                        hs.append((k, v))
                if guarded and b"cache-control" not in names:
                    hs.append((b"cache-control", b"no-store"))
                message = dict(message, headers=hs)
            await send(message)

        hdrs = {k.lower(): v for k, v in scope.get("headers", [])}
        if scope["method"] not in SAFE_METHODS and not self._origin_ok(scope, hdrs):
            await error_response(403, "forbidden", "Cross-origin request refused.")(scope, receive, send2)
            return
        limit = self.s.max_package_bytes if path == PACKAGE_PATH else self.s.photo_search_max_bytes if path == PHOTO_SEARCH_PATH and scope["method"] == "POST" else self.s.json_limit_bytes
        cl = hdrs.get(b"content-length")
        if cl is not None:
            try:
                n = int(cl)
            except ValueError:
                n = -1
            if n < 0:
                await error_response(400, "bad_request", "Bad request.")(scope, receive, send2)
                return
            if n > limit:
                await error_response(413, "payload_too_large", "Request too large.")(scope, receive, send2)
                return
        seen = 0

        async def receive2():
            nonlocal seen
            msg = await receive()
            if msg["type"] == "http.request":
                seen += len(msg.get("body", b""))
                if seen > limit:
                    raise BodyTooLarge()
            return msg

        await self.app(scope, receive2, send2)

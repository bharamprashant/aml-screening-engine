"""HTTP hardening: security headers and a simple rate limit.

* Headers: no framing, no MIME sniffing, strict referrer, a restrictive Content-Security-Policy
  (the UI uses no external scripts), HSTS when served over HTTPS.
* Rate limit: fixed window per API key (or client IP when no key), in memory, per process.
  Enough for a single-instance prototype; a shared store (Redis) is needed when scaled out.
* Request bodies are capped to stop oversized uploads (list uploads use the CLI instead).
"""

from __future__ import annotations

import hashlib
import os
import time
from collections import defaultdict

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, HTMLResponse

LIMIT = int(os.environ.get("NEXUS_RATE_LIMIT_PER_MIN", "120"))
PUBLIC_LIMIT = int(os.environ.get("NEXUS_PUBLIC_LIMIT_PER_MIN", "10"))   # stricter for unauthenticated sandbox use
PUBLIC_PATHS = ("/try", "/fraud-demo", "/monitor", "/v1/sandbox/", "/mcp")
MCP_LIMIT = int(os.environ.get("NEXUS_MCP_LIMIT_PER_MIN", "30"))     # a short AI conversation makes several calls
MAX_BODY = int(os.environ.get("NEXUS_MAX_BODY_BYTES", str(2 * 1024 * 1024)))
CSP = ("default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' https://cdn.jsdelivr.net; "
       "img-src 'self' data: https://fastapi.tiangolo.com; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")

# Swagger UI and ReDoc load their stylesheet, script, fonts and a web worker from a CDN. Only these two pages get the
# wider policy (the 0.5 build blocked the stylesheet, so /docs showed as unstyled text).
DOCS_CSP = ("default-src 'self'; style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
            "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; font-src https://fonts.gstatic.com https://cdn.jsdelivr.net data:; "
            "img-src 'self' data: https://fastapi.tiangolo.com https://cdn.redoc.ly; worker-src blob:; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def install_security(app: FastAPI) -> None:
    windows: dict[str, list] = defaultdict(lambda: [0.0, 0])

    @app.middleware("http")
    async def guard(request: Request, call_next):
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > MAX_BODY:
            return JSONResponse({"detail": "request too large"}, status_code=413)
        ip = request.headers.get("x-forwarded-for", "").split(",")[0].strip() or (request.client.host if request.client else "?")
        public_path = request.url.path.startswith(PUBLIC_PATHS) and request.method == "POST"
        who = ("public:" + ip) if public_path else (request.headers.get("x-api-key") or request.cookies.get("nx_key") or ip)
        limit = (MCP_LIMIT if request.url.path.startswith("/mcp") else PUBLIC_LIMIT) if public_path else LIMIT
        bucket = hashlib.sha256(who.encode()).hexdigest()[:16]      # never keep raw keys or IPs in memory maps
        now = time.monotonic()
        w = windows[bucket]
        if now - w[0] > 60:
            w[0], w[1] = now, 0
        w[1] += 1
        if w[1] > limit and request.url.path != "/health":
            if "text/html" in request.headers.get("accept", ""):
                return HTMLResponse("<!doctype html><meta charset=utf-8><title>Slow down</title><body style='font-family:sans-serif;max-width:36rem;margin:3rem auto'>"
                                    "<h1>Too many requests</h1><p>The public demo allows 10 requests a minute per visitor. Wait about a minute and go back.</p>"
                                    "<p><a href='/'>Home</a></p>", status_code=429, headers={"Retry-After": "60"})
            return JSONResponse({"detail": "rate limit exceeded"}, status_code=429, headers={"Retry-After": "60"})
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        # The OpenAPI pages (/docs, /redoc) need an inline bootstrap script; everything else gets the strict policy.
        resp.headers["Content-Security-Policy"] = DOCS_CSP if request.url.path in ("/docs", "/redoc") else CSP
        resp.headers["Cache-Control"] = "no-store"
        if request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https":
            resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return resp

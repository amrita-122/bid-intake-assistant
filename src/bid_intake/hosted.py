"""ASGI entry point for hosting the app under a path prefix, next to the public walkthrough page.

On Vercel the walkthrough is static (served from public/ at /) and this app lives at /app/:

    /app/            the web UI (behind BID_INTAKE_UI_PASSWORD)
    /app/api/...     its API

The front end uses relative URLs, so the same files work at / locally and at /app/ here.
The Power Automate endpoints stay off unless BID_INTAKE_FLOW_KEY is set: they hand work to a
background thread, which a serverless function may freeze once the response is sent.
"""

from __future__ import annotations

import os

# Serverless hosts only allow writes under /tmp. Must be set before the store is imported.
if os.environ.get("VERCEL") and not os.environ.get("BID_INTAKE_DATA"):
    os.environ["BID_INTAKE_DATA"] = "/tmp/bid-intake"

from fastapi import FastAPI  # noqa: E402
from fastapi.responses import RedirectResponse  # noqa: E402

from .app import app as bid_app  # noqa: E402

BASE = "/" + os.environ.get("BID_INTAKE_BASE_PATH", "app").strip("/")

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def require_password_when_public(request, call_next):
    """Fail closed: on a public host, never serve the live app without a password.

    Without BID_INTAKE_UI_PASSWORD anyone with the link could upload documents and spend the
    Anthropic credit. Offline mode (fixtures, no API calls) is allowed for preview testing.
    """
    public = bool(os.environ.get("VERCEL") or os.environ.get("BID_INTAKE_PUBLIC"))
    configured = os.environ.get("BID_INTAKE_UI_PASSWORD") or os.environ.get("BID_INTAKE_OFFLINE") == "1"
    if public and not configured:
        from fastapi.responses import PlainTextResponse

        return PlainTextResponse("The live app is not configured yet (no password set).", status_code=503)
    return await call_next(request)


@app.get(BASE, include_in_schema=False)
def _slash() -> RedirectResponse:
    # Relative URLs in the page only resolve under /app/, not /app.
    return RedirectResponse(BASE + "/", status_code=308)


app.mount(BASE, bid_app)

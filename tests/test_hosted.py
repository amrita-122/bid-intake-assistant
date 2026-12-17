"""Hosting under /app (Vercel): relative URLs, password, flow endpoints off, fail-closed guard."""

from __future__ import annotations

import importlib

import pytest


@pytest.fixture
def hosted(tmp_path, monkeypatch):
    def make(**env):
        for k in ("BID_INTAKE_UI_PASSWORD", "BID_INTAKE_FLOW_KEY", "VERCEL", "BID_INTAKE_OFFLINE"):
            monkeypatch.delenv(k, raising=False)
        monkeypatch.setenv("BID_INTAKE_DATA", str(tmp_path))
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        from bid_intake import app as app_mod
        from bid_intake import hosted as hosted_mod
        from bid_intake import store

        importlib.reload(store)
        importlib.reload(app_mod)
        importlib.reload(hosted_mod)
        from fastapi.testclient import TestClient

        return TestClient(hosted_mod.app, follow_redirects=False)

    return make


def test_mounted_app_with_password(hosted):
    c = hosted(BID_INTAKE_OFFLINE="1", BID_INTAKE_UI_PASSWORD="pw", VERCEL="1")
    assert c.get("/app").status_code == 308 and c.get("/app").headers["location"] == "/app/"
    assert c.get("/app/").status_code == 401 and c.get("/app/api/bids").status_code == 401
    auth = ("estimator", "pw")
    page = c.get("/app/", auth=auth)
    assert page.status_code == 200 and 'src="static/app.js"' in page.text  # relative, works under /app/
    assert c.get("/app/static/app.js", auth=auth).status_code == 200
    bid = c.post("/app/api/extract-sample", auth=auth).json()
    assert c.get(f"/app/api/bids/{bid['id']}/excel", auth=auth).status_code == 200
    assert c.post("/app/api/flow/intake", json={}).status_code == 503  # flow off without a key


def test_public_host_without_password_fails_closed(hosted):
    c = hosted(VERCEL="1")
    r = c.get("/app/")
    assert r.status_code == 503 and "not configured" in r.text
    assert c.post("/app/api/extract-sample").status_code == 503


def test_local_without_password_still_open(hosted):
    c = hosted(BID_INTAKE_OFFLINE="1")
    assert c.get("/app/").status_code == 200

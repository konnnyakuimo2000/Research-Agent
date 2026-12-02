"""サイトのアイコン（/api/favicon）: 鍵を求める・受け取る大きさに上限がある（精査 3）。"""

from __future__ import annotations

import io

import httpx
from fastapi.testclient import TestClient
from PIL import Image

from research_agent import assets
from research_agent.gateway.app import create_app
from research_agent.gateway.registry import Registry
from research_agent.tools import http


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", (64, 64), (255, 0, 0, 255)).save(buf, format="PNG")
    return buf.getvalue()


def test_favicon_needs_the_gateway_key(tmp_path, monkeypatch):
    called = []
    monkeypatch.setattr(assets, "favicon", lambda host, dir_: called.append(host) or b"")
    c = TestClient(create_app(registry=Registry([]), runs_dir=tmp_path, api_key="secret", resume=False, catalog=False))
    assert c.get("/api/favicon", params={"host": "example.org"}).status_code == 401
    assert called == []                                                  # 鍵がなければ取りに行かない
    assert c.get("/api/favicon", params={"host": "example.org", "key": "secret"}).status_code == 204
    assert c.get("/api/favicon", params={"host": "example.org"},
                 headers={"Authorization": "Bearer secret"}).status_code == 204
    assert called == ["example.org", "example.org"]


def test_favicon_limits_what_it_receives(tmp_path, monkeypatch):
    calls = []

    def fake_get(url, **kw):
        calls.append((url, kw.get("max_bytes")))
        if url == "https://example.org/":
            raise http.ResponseTooLarge("大きすぎる")                    # ページは大きすぎる → /favicon.ico だけ試す
        return httpx.Response(200, headers={"content-type": "image/png"}, content=_png(),
                              request=httpx.Request("GET", url))

    monkeypatch.setattr(http, "get", fake_get)
    data = assets.favicon("example.org", tmp_path)
    assert data.startswith(b"\x89PNG")
    assert calls == [("https://example.org/", assets.FAVICON_PAGE_BYTES),
                     ("https://example.org/favicon.ico", assets.FAVICON_BYTES)]

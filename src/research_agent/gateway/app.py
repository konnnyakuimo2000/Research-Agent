"""ゲートウェイの API と画面。

    uv run uvicorn --factory research_agent.gateway.app:create_app --port 8100

画面の API（/api/*）:
    GET  /api/agents                       つないでいるエージェント（名乗りの要約と、つながるか）
    POST /api/agents {url, key}            エージェントを足す（名乗りを読んで確かめる）。DELETE /api/agents/{id} で外す
    POST /api/runs                         {request, agent, settings, models, files} → 依頼を始める。settings は
                                           エージェントの settings_schema で確かめる
    GET  /api/runs                         これまでの依頼（新しい順）
    GET  /api/runs/{id}/events             イベントの流れ（SSE。契約の封筒の形。?after= か Last-Event-ID より後から）
    POST /api/runs/{id}/answer|pause|resume|cancel
    DELETE /api/runs/{id}                  終わった依頼を消す（一覧・イベント・結果）。終わっていなければ 409
    GET  /api/runs/{id}/result             結果（報告と成果物）
    GET  /api/runs/{id}/llm-log            LLM とのやり取りの記録（テキスト。?download=1 でファイルとして）
    GET  /api/status?agent=…               そのエージェントが使うモデルなどにつながるか
    GET  /api/models                       モデルの窓口のモデル（役割の既定・能力・外部か・値段・使えるか）。
                                           POST /api/runs の models で選び直せる
    GET  /api/runs/{id}/usage              その調査の費用（モデルの窓口が数えたもの）
    GET  /api/models/status                モデルごとの接続の状態・使用量、今日の費用と上限
    POST /api/models/local/check, POST /api/models/local   ローカルのサーバー（OpenAI 互換の URL）のモデルを足す
    GET|POST /api/models/keys, POST /api/models/keys/check, DELETE /api/models/keys/{id}
                                           Web API の鍵（モデルの窓口の /v1/keys へ渡す。鍵は残さない）
    POST /api/files?agent=…                ファイルを添付する（本文 = バイト。X-File-Name = URL エンコードした名前）
    GET|DELETE /api/files/{id}             添付したファイルを返す（いつも attachment）／依頼に使っていないものを消す
    GET  /api/favicon, /api/image          サイトのアイコンと画像（ゲートウェイが取得して配る）
    GET  /api/plugins/asset-key            プラグイン（sandbox の iframe）に渡す鍵。アイコンと画像だけに使える
画面のプラグイン: GET /plugins/{agent}/plugin.js   エージェントの名乗りの ui.plugin を取って配る（鍵は要らない。
                                           取れたものは runs/.plugins/ に置き、エージェントが止まっていても記録を再生できる）
OpenAI 互換の入口: /v1/models, /v1/chat/completions（openai_compat）

AGENT_API_KEY を設定すると、画面の API と OpenAI 互換の入口に鍵を求める。
"""

from __future__ import annotations

import hashlib
import hmac
import mimetypes
import os
import re
import time
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import quote, unquote

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import PlainTextResponse, RedirectResponse, Response, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from research_agent import assets
from research_agent.agentkit import protocol
from research_agent.gateway import openai_compat
from research_agent.gateway.files import FileRejected
from research_agent.gateway.core import Gateway, RunBusy, Unavailable, flat_events
from research_agent.gateway.models import GatewayReply, ModelCatalog, ModelChoiceError
from research_agent.gateway.registry import AgentError, Registry
from research_agent.gateway.settings import SettingsError
from research_agent.gateway.store import RunStore

HEARTBEAT_SECONDS = 15
# PWA のアプリの情報。OS の MIME の表にないことがある（Docker の slim イメージなど）
mimetypes.add_type("application/manifest+json", ".webmanifest")

UI_DIR = Path(__file__).resolve().parents[1] / "ui"     # webui/ のビルド結果（npm run build。git の外）
DESKTOP_ORIGINS = ("http://tauri.localhost", "https://tauri.localhost", "tauri://localhost")   # Windows・macOS/Linux の Tauri
KEY_REQUIRED = ("研究室の入口（HTTPS）から使うには、ゲートウェイの鍵が要ります。.env の AGENT_API_KEY に"
                "長いランダムな文字列を入れて、ゲートウェイを起動し直してください（docs/setup.md「研究室で共有する」）。")
UI_MISSING = "画面がビルドされていません。webui/ で `npm ci` と `npm run build` を実行してください（docs/setup.md）。"


class UIFiles(StaticFiles):
    """画面のファイル。index.html はブラウザに毎回確かめさせる（更新した画面が、古い版のまま使われないように）。
    assets/ の中は名前に中身のハッシュが入っているので、長く覚えさせてよい。"""

    def file_response(self, full_path, *args, **kwargs):
        response = super().file_response(full_path, *args, **kwargs)
        immutable = Path(full_path).parent.name == "assets"
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if immutable else "no-cache"
        return response


def create_app(registry: Registry | None = None, runs_dir: Path | None = None, api_key: str | None = None,
               resume: bool = True, catalog: ModelCatalog | None | bool = True, openai_entry: bool = True) -> FastAPI:
    """openai_entry: OpenAI 互換の入口（/v1。Open WebUI がエージェントを呼ぶ）を載せる。Hub は /v1 をモデルに使うので載せない。"""
    from research_agent.config import REPO_ROOT

    runs_dir = runs_dir or REPO_ROOT / "runs"
    registry = registry or Registry.from_file(REPO_ROOT / "config" / "agents.toml")
    api_key = os.getenv("AGENT_API_KEY", "") if api_key is None else api_key
    if catalog is True:
        catalog = ModelCatalog.from_env()          # MODEL_GATEWAY_URL がなければ、モデルの選び直しはできない
    registry.use_book(runs_dir / ".secrets" / "agents.json")   # 画面から足したエージェント
    gw = Gateway(registry, RunStore(runs_dir), catalog or None)
    assets_dir = runs_dir / ".assets"
    app = FastAPI(title="research_agent gateway")
    app.state.gateway = gw

    # 研究室で共有するとき（Caddy の HTTPS の入口を通った依頼）は、鍵を必須にする。鍵がないまま外に出すと、
    # 研究室の誰でも調査を始め・消し、モデルの鍵を足せてしまうため。入口を通ったかは X-Forwarded-For で分かる
    # （この PC の localhost:8100 と、Docker の中の Open WebUI はそのまま使える）
    @app.middleware("http")
    async def require_key_behind_proxy(request: Request, call_next):
        path = request.url.path
        if not api_key and "x-forwarded-for" in request.headers and (path.startswith("/api/") or path.startswith("/v1/")):
            return PlainTextResponse(KEY_REQUIRED, status_code=403)
        return await call_next(request)

    # デスクトップアプリ（webui/src-tauri。画面の出どころは http(s)://tauri.localhost）から API を呼べるようにする。
    # 足すときは AGENT_UI_ORIGINS（カンマ区切り）。鍵（AGENT_API_KEY）の確かめはそのまま効く。
    # 一番外側に置く（鍵を求める前に、ブラウザの事前の問い合わせ OPTIONS に答えるため）
    origins = [*DESKTOP_ORIGINS, *(o.strip() for o in os.getenv("AGENT_UI_ORIGINS", "").split(",") if o.strip())]
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "DELETE"],
                       allow_headers=["Authorization", "Content-Type", "X-File-Name"], max_age=600)

    def check_key(authorization: str | None, key: str | None = None) -> None:
        # EventSource はヘッダーを付けられないので、?key= でも受ける
        if api_key and authorization != f"Bearer {api_key}" and key != api_key:
            raise HTTPException(status_code=401, detail="API キーが違います")

    # プラグイン（他人のコードが sandbox の iframe で動く）には本当の鍵を渡さない。アイコンと画像だけに使える鍵を渡す
    asset_key = hmac.new(api_key.encode(), b"plugin-assets", hashlib.sha256).hexdigest()[:32] if api_key else ""

    def check_asset_key(authorization: str | None, key: str | None) -> None:
        if not (asset_key and key and hmac.compare_digest(key, asset_key)):
            check_key(authorization, key)

    def call(fn, *args):
        """エージェントの返事を、画面向けの状態コードにする。"""
        try:
            return fn(*args)
        except KeyError:
            raise HTTPException(status_code=404, detail="この依頼はありません") from None
        except Unavailable as e:
            raise HTTPException(status_code=503, detail=f"エージェントにつながりません: {e}") from None
        except AgentError as e:
            raise HTTPException(status_code=e.status if e.status in (400, 404, 409) else 502, detail=e.detail) from None
        except FileRejected as e:
            raise HTTPException(status_code=e.status, detail=str(e)) from None
        except (ModelChoiceError, SettingsError) as e:
            raise HTTPException(status_code=400, detail=str(e)) from None
        except RunBusy as e:
            raise HTTPException(status_code=409, detail=str(e)) from None

    if openai_entry:
        compat = openai_compat.router(gw, check_key)
        app.state.sessions = compat.sessions
        app.include_router(compat)

    @app.get("/health")
    def health() -> dict:
        return {"ok": True}

    @app.get("/api/agents")
    def api_agents(authorization: str | None = Header(default=None)) -> dict:
        check_key(authorization)
        return {"agents": gw.agents(), "default": registry.default}

    # エージェントを画面から足す・外す（docs/oss_webui_design.md 4.1）。名乗りを読んで確かめてから足す
    @app.post("/api/agents")
    def api_agent_add(body: dict, authorization: str | None = Header(default=None)) -> dict:
        check_key(authorization)
        client = call(registry.add, str(body.get("url", "")), str(body.get("key", "")))
        return next(a for a in gw.agents() if a["id"] == client.id)

    @app.delete("/api/agents/{agent_id}")
    def api_agent_remove(agent_id: str, authorization: str | None = Header(default=None)) -> dict:
        check_key(authorization)
        try:
            registry.remove(agent_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="No such agent") from None
        except AgentError as e:
            raise HTTPException(status_code=e.status, detail=e.detail) from None
        return {"id": agent_id, "removed": True}

    @app.post("/api/runs")
    def api_start(body: dict, authorization: str | None = Header(default=None)) -> dict:
        check_key(authorization)
        request = str(body.get("request", "")).strip()
        if not request:
            raise HTTPException(status_code=400, detail="依頼が空です")
        models = body.get("models") or {}
        if not isinstance(models, dict):
            raise HTTPException(status_code=400, detail="models は {役割: モデル} の形にしてください")
        settings = body.get("settings") or {}
        if not isinstance(settings, dict):
            raise HTTPException(status_code=400, detail="settings は {名前: 値} の形にしてください")
        files = body.get("files") or []
        if not isinstance(files, list):
            raise HTTPException(status_code=400, detail="files はファイルの id の一覧にしてください")
        return call(lambda: gw.start(str(body.get("agent", "")), request, models=models, settings=settings,
                                     files=[str(f) for f in files]))

    # ---- ファイル（仕様書 V2.0 の 6.3） ----

    @app.post("/api/files")
    async def api_add_file(request: Request, agent: str = "", x_file_name: str = Header(default=""),
                           authorization: str | None = Header(default=None)) -> dict:
        check_key(authorization)
        limit, data = gw.files.max_bytes, bytearray()
        async for chunk in request.stream():          # 大きさは受け取りながら数える（Content-Length は信じない）
            data += chunk
            if len(data) > limit:
                raise HTTPException(status_code=413, detail=f"1 ファイルは {limit // 1024 // 1024} MB までです")
        return await run_in_threadpool(call, gw.files.add, agent, unquote(x_file_name), bytes(data))

    @app.get("/api/files/{file_id}")
    def api_get_file(file_id: str, key: str | None = None, authorization: str | None = Header(default=None)) -> Response:
        check_key(authorization, key)
        found = gw.files.read(file_id)
        if found is None:
            raise HTTPException(status_code=404, detail="このファイルはありません")
        meta, data = found
        # 画面の出どころで動かさない: いつもダウンロードにし、HTML などは文字として返す
        media = meta["media_type"] if not meta["media_type"].startswith("text/") else "text/plain; charset=utf-8"
        return Response(data, media_type=media, headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(meta['name'])}",
            "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})

    @app.delete("/api/files/{file_id}")
    def api_delete_file(file_id: str, authorization: str | None = Header(default=None)) -> dict:
        check_key(authorization)
        return call(gw.files.discard, file_id)

    @app.delete("/api/runs/{run_id}")
    def api_delete(run_id: str, authorization: str | None = Header(default=None)) -> dict:
        check_key(authorization)
        return call(gw.delete, run_id)

    @app.post("/api/runs/{run_id}/answer")
    def api_answer(run_id: str, body: dict, authorization: str | None = Header(default=None)) -> dict:
        check_key(authorization)
        return call(gw.answer, run_id, str(body.get("answer", "")).strip())

    for action in ("pause", "resume", "cancel"):
        def control(run_id: str, authorization: str | None = Header(default=None), _action: str = action) -> dict:
            check_key(authorization)
            return call(gw.control, run_id, _action)
        app.post(f"/api/runs/{{run_id}}/{action}", name=f"api_{action}")(control)

    @app.get("/api/models")
    def api_models(authorization: str | None = Header(default=None)) -> dict:
        check_key(authorization)
        value = gw.models()
        if value is None:
            return {"available": False, "error": gw.catalog.error if gw.catalog else "モデルの窓口を使っていない",
                    "default": "", "roles": {}, "models": []}
        return {"available": True, "default": value.get("default", ""), "roles": value.get("roles", {}),
                "models": [{k: m.get(k) for k in ("id", "title", "provider", "upstream_model", "capabilities",
                                                  "context_tokens", "default", "external", "price", "available",
                                                  "unavailable")} for m in value.get("data", [])]}

    @app.get("/api/models/status")
    def api_models_status(authorization: str | None = Header(default=None)) -> dict:
        check_key(authorization)
        value = gw.catalog.status() if gw.catalog else None
        if value is None:
            return {"available": False, "models": {}, "spend": {}}
        return {"available": True, **value}

    def keys_call(method: str, path: str = "", body: dict | None = None, resource: str = "/keys") -> dict:
        if gw.catalog is None:
            raise HTTPException(status_code=503, detail="モデルの窓口を使っていないため、鍵を入れられません")
        try:
            return gw.catalog.keys(method, path, body, resource)
        except GatewayReply as e:
            raise HTTPException(status_code=e.status, detail=e.detail) from None

    @app.get("/api/models/keys")
    def api_keys(authorization: str | None = Header(default=None)) -> dict:
        check_key(authorization)
        return keys_call("GET")

    @app.post("/api/models/keys/check")
    def api_keys_check(body: dict, authorization: str | None = Header(default=None)) -> dict:
        check_key(authorization)
        return keys_call("POST", "/check", {"key": str(body.get("key", ""))})

    @app.post("/api/models/keys")
    def api_keys_add(body: dict, authorization: str | None = Header(default=None)) -> dict:
        check_key(authorization)
        return keys_call("POST", "", {"key": str(body.get("key", "")), "models": body.get("models") or []})

    # ローカルのサーバー（OpenAI 互換の URL。Ollama・LM Studio など）。外すときは /api/models/keys/{id}
    @app.post("/api/models/local/check")
    def api_local_check(body: dict, authorization: str | None = Header(default=None)) -> dict:
        check_key(authorization)
        return keys_call("POST", "/check", {"url": str(body.get("url", "")), "key": str(body.get("key", ""))}, "/local")

    @app.post("/api/models/local")
    def api_local_add(body: dict, authorization: str | None = Header(default=None)) -> dict:
        check_key(authorization)
        return keys_call("POST", "", {"url": str(body.get("url", "")), "key": str(body.get("key", "")),
                                      "models": body.get("models") or []}, "/local")

    @app.delete("/api/models/keys/{entry_id}")
    def api_keys_remove(entry_id: str, authorization: str | None = Header(default=None)) -> dict:
        check_key(authorization)
        return keys_call("DELETE", "/" + entry_id)

    @app.get("/api/runs/{run_id}/usage")
    def api_run_usage(run_id: str, authorization: str | None = Header(default=None)) -> dict:
        check_key(authorization)
        if gw.store.get(run_id) is None:
            raise HTTPException(status_code=404, detail="その依頼はありません")
        value = gw.usage(run_id)
        if value is None:
            raise HTTPException(status_code=503, detail="モデルの窓口につながりません")
        return value

    @app.get("/api/runs")
    def api_runs(authorization: str | None = Header(default=None), key: str | None = None) -> dict:
        check_key(authorization, key)
        return {"runs": gw.listing()}

    @app.get("/api/runs/{run_id}/result")
    def api_result(run_id: str, authorization: str | None = Header(default=None), key: str | None = None) -> dict:
        check_key(authorization, key)
        result = gw.result(run_id)
        if result is None:
            raise HTTPException(status_code=404, detail="結果はありません")
        return result

    @app.get("/api/runs/{run_id}/llm-log")
    def api_llm_log(run_id: str, download: int = 0, key: str | None = None,
                    authorization: str | None = Header(default=None)) -> PlainTextResponse:
        check_key(authorization, key)
        text = call(gw.llm_log, run_id)
        if text is None:
            raise HTTPException(status_code=404, detail="この調査の LLM とのやり取りの記録はありません"
                                                        "（記録を始める前の調査か、モデルの窓口を通していない）")
        headers = {"Content-Disposition": f'attachment; filename="{run_id}-llm.txt"'} if download else {}
        return PlainTextResponse(text, headers=headers)

    @app.get("/api/runs/{run_id}/events")
    def api_events(run_id: str, request: Request, after: int = 0, key: str | None = None,
                   authorization: str | None = Header(default=None)):
        check_key(authorization, key)
        last = request.headers.get("last-event-id")
        seq = max(after, int(last) if last and last.isdigit() else 0)

        def gen() -> Iterator[str]:
            if gw.store.get(run_id) is None:
                yield protocol.sse_signal("missing")
                return
            for env in gw.follow(run_id, seq, HEARTBEAT_SECONDS):
                yield ": ping\n\n" if env is None else protocol.sse(env)
            yield protocol.sse_signal("end")

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    status_cache: dict[str, tuple[float, dict]] = {}

    @app.get("/api/status")
    def api_status(agent: str = "") -> dict:
        """エージェントと、エージェントが使うモデル・検索につながるか（20 秒覚えておく）。"""
        try:
            client = registry.get(agent)
        except KeyError:
            raise HTTPException(status_code=404, detail="このエージェントはありません") from None
        cached = status_cache.get(client.id)
        if cached and time.time() - cached[0] < 20:
            return cached[1]
        try:
            h = client.health()
            value = {"agent": client.id, "ok": True, "model": h.get("model", ""), "checks": h.get("checks", {})}
        except Exception as e:  # noqa: BLE001 - つながらない理由を画面に出す
            value = {"agent": client.id, "ok": False, "error": type(e).__name__, "model": "", "checks": {}}
        status_cache[client.id] = (time.time(), value)
        return value

    @app.get("/api/favicon")
    def api_favicon(host: str, key: str | None = None, authorization: str | None = Header(default=None)) -> Response:
        # ゲートウェイに外のサイトを取りに行かせ、runs/.assets/ にファイルを作るので、ほかの API と同じく鍵を求める
        check_asset_key(authorization, key)
        data = assets.favicon(host, assets_dir)
        if not data:
            return Response(status_code=204)
        return Response(data, media_type="image/png", headers={"Cache-Control": "max-age=86400"})

    @app.get("/api/image")
    def api_image(run: str, src: str, key: str | None = None,
                  authorization: str | None = Header(default=None)) -> Response:
        # research/v1 の画像（その依頼のイベントに出てきた画像だけを配る）
        check_asset_key(authorization, key)
        data = assets.image(src, flat_events(gw.events(run)), assets_dir)
        if not data:
            return Response(status_code=404)
        return Response(data, media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})

    @app.get("/api/plugins/asset-key")
    def api_plugin_asset_key(authorization: str | None = Header(default=None)) -> dict:
        check_key(authorization)
        return {"key": asset_key}

    plugins_dir = runs_dir / ".plugins"

    @app.get("/plugins/{agent_id}/plugin.js")
    def plugin_file(agent_id: str) -> Response:
        # エージェントの画面のプラグイン。名乗りに書いたファイルだけを取りに行く（任意の URL は取らない）
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", agent_id) or agent_id.startswith("."):
            raise HTTPException(status_code=404, detail="no plugin")
        cached = plugins_dir / f"{agent_id}.js"
        data = None
        try:
            client = registry.get(agent_id)
            path = ((client.manifest() or {}).get("ui") or {}).get("plugin")
            if path:
                data = client.ui_file(str(path))
                plugins_dir.mkdir(parents=True, exist_ok=True)
                cached.write_bytes(data)
        except (KeyError, AgentError, httpx.HTTPError):
            data = None
        if data is None and cached.is_file():
            data = cached.read_bytes()     # エージェントが止まっていても、前に取ったもので記録を再生できる
        if data is None:
            raise HTTPException(status_code=404, detail="no plugin")
        return Response(data, media_type="text/javascript; charset=utf-8",
                        headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})

    @app.get("/")
    def root() -> RedirectResponse:
        return RedirectResponse("/ui/")

    if (UI_DIR / "index.html").exists():
        app.mount("/ui", UIFiles(directory=UI_DIR, html=True), name="ui")
    else:
        @app.get("/ui/{path:path}")
        def ui_missing(path: str) -> Response:
            return Response(UI_MISSING, status_code=503, media_type="text/plain; charset=utf-8")
    if resume:
        gw.resume_live()
        gw.watch()          # 止まった中継をつなぎ直す見張り
    return app

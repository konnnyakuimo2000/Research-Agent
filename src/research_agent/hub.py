"""Hub: the web UI, the run records and the model gateway in one process (docs/oss_webui_design.md 3, P3).

    uv run python -m research_agent.hub --port 8100 --examples

- /ui and /api/*: the gateway (agents are registered in the UI, Settings › Agent › Add, or in config/agents.toml)
- /v1/*: the model gateway (OpenAI-compatible). Agents call it with model="role:<role>" and never hold API keys.
  Models are added in the UI: a local OpenAI-compatible server (Ollama, LM Studio, llama.cpp, vLLM) or an API key
- --examples also starts the example agents (echo, panels demo) on 127.0.0.1 and registers them

Data (runs, keys, spend) goes to --data (default ./hub-data, or HUB_DATA). The OpenAI-compatible entrance for agents
(used by Open WebUI in the Research-Agent stack) is not part of the hub.
"""

from __future__ import annotations

import argparse
import logging
import os
import threading
from pathlib import Path

import httpx
from fastapi import FastAPI
from starlette.testclient import TestClient

from research_agent.gateway.app import create_app as create_gateway
from research_agent.gateway.models import ModelCatalog
from research_agent.gateway.registry import AgentClient, AgentEntry, Registry, TIMEOUT
from research_agent.modelgw.app import create_app as create_modelgw
from research_agent.modelgw.registry import load_catalog

log = logging.getLogger(__name__)
EXAMPLES = {"echo": ("examples.echo_agent", 8111), "panels-demo": ("examples.panels_agent", 8112)}


def _model_gateway(data: Path, models_config: Path | None, key: str, http: httpx.Client | None = None) -> FastAPI:
    specs, default, roles, limits = [], None, {}, {}
    if models_config and models_config.exists():
        c = load_catalog(models_config)
        specs, default, roles, limits = c.specs, c.default, c.roles, c.limits
    return create_modelgw(specs=specs, default=default, roles=roles, limits=limits, key=key, http_client=http,
                          spend_file=data / "model_spend.json", keys_file=data / ".secrets" / "model_keys.json",
                          log_dir=data / "llm_logs")


def create_hub(data: Path | None = None, agents_config: Path | None = None, models_config: Path | None = None,
               examples: dict[str, str] | None = None, api_key: str | None = None,
               model_http: httpx.Client | None = None) -> FastAPI:
    """examples: 例のエージェントの id → URL（すでに動いているもの）。model_http: モデルを呼ぶ HTTP の部品（テスト用）。"""
    data = Path(data or os.getenv("HUB_DATA", "") or "hub-data").resolve()
    data.mkdir(parents=True, exist_ok=True)
    api_key = os.getenv("AGENT_API_KEY", "") if api_key is None else api_key
    model_key = os.getenv("MODEL_GATEWAY_KEY", "") or api_key          # 鍵を入れた Hub では、モデルにも鍵を求める
    mg = _model_gateway(data, models_config or (Path(p) if (p := os.getenv("MODELS_CONFIG")) else None), model_key, model_http)
    catalog = ModelCatalog("http://hub/v1", model_key, TestClient(mg))  # 同じプロセスの窓口を、HTTP を通さずに読む
    http = httpx.Client(trust_env=False, timeout=TIMEOUT)
    agents_config = agents_config or (Path(p) if (p := os.getenv("AGENTS_CONFIG")) else None)
    registry = Registry.from_file(agents_config, http) if agents_config else Registry([])
    registry.http = http
    for aid, url in (examples or {}).items():
        if aid not in registry.clients:
            registry._put(AgentClient(AgentEntry(aid, url), http))
    app = create_gateway(registry=registry, runs_dir=data, api_key=api_key, catalog=catalog, openai_entry=False)
    app.title = "agent hub"
    for route in mg.router.routes:                                     # /v1/*（モデル）を同じアプリに載せる
        if getattr(route, "path", "").startswith("/v1/"):
            app.router.routes.append(route)
    app.state.modelgw = mg
    return app


def _serve_example(module: str, port: int) -> None:
    import importlib

    import uvicorn

    app = importlib.import_module(module).create_app(key="")
    uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")).run()


def main(argv: list[str] | None = None) -> None:
    import uvicorn

    ap = argparse.ArgumentParser(prog="hub", description=__doc__.split("\n\n")[0])
    ap.add_argument("--host", default=os.getenv("HUB_HOST", "127.0.0.1"))
    ap.add_argument("--port", type=int, default=int(os.getenv("HUB_PORT", "8100")))
    ap.add_argument("--data", default=os.getenv("HUB_DATA", "hub-data"))
    ap.add_argument("--agents", default=os.getenv("AGENTS_CONFIG", ""), help="agents.toml (optional)")
    ap.add_argument("--models", default=os.getenv("MODELS_CONFIG", ""), help="models.toml (optional)")
    ap.add_argument("--examples", action="store_true", default=os.getenv("HUB_EXAMPLES", "") == "1",
                    help="start and register the example agents")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    examples = {}
    if a.examples:
        os.environ.setdefault("MODEL_URL", f"http://127.0.0.1:{a.port}/v1")     # 例のエージェントは Hub のモデルを使う
        key = os.getenv("MODEL_GATEWAY_KEY", "") or os.getenv("AGENT_API_KEY", "")
        if key:
            os.environ.setdefault("MODEL_KEY", key)
        for aid, (module, port) in EXAMPLES.items():
            threading.Thread(target=_serve_example, args=(module, port), daemon=True, name=f"example-{aid}").start()
            examples[aid] = f"http://127.0.0.1:{port}"
    app = create_hub(Path(a.data), Path(a.agents) if a.agents else None, Path(a.models) if a.models else None, examples)
    uvicorn.run(app, host=a.host, port=a.port)


if __name__ == "__main__":
    main()

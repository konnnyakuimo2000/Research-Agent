"""実行の形（APP_ENV・MODEL_MODE）と、研究室の LLM に頼らない起動（src/research_agent/runtime.py・model_gateway.py）。

前は docker-compose.yml のすべてのサービスが VL_BASE_URL を必須にしていて、外部の API だけの環境（Codespaces）でも
ダミーの URL を入れないと起動できなかった。窓口も config/models.toml の lab-qwen の接続先がないと止まっていた。
- MODEL_MODE=external（Codespaces の既定）では VL_BASE_URL を使わず、lab-qwen は読み込まれず、研究室に送らない
- モデルが 1 つもなくても窓口は起動し、足し方を日本語で知らせる。外部の API へ黙って回さない
- 研究室の環境（VL_BASE_URL あり・APP_ENV なし）は前と同じ（hybrid: 研究室の LLM ＋ 画面から足した API）
"""

from __future__ import annotations

import httpx
import pytest
from fastapi.testclient import TestClient

from research_agent import runtime
from research_agent.agents import model_status
from research_agent.config import Settings

KEY = "k" * 32
REPO_MODELS = runtime.__file__.rsplit("src", 1)[0] + "config/models.toml"


def test_defaults_keep_the_lab_setup_and_need_nothing_elsewhere():
    lab = runtime.resolve({"VL_BASE_URL": "http://llm.lab.example:8080/v1", "SEARXNG_SECRET": "s" * 40})
    assert (lab.app_env, lab.model_mode, lab.lab_llm, lab.errors) == ("local", "hybrid", True, [])   # 前と同じ
    bare = runtime.resolve({})
    assert (bare.app_env, bare.model_mode, bare.lab_llm, bare.errors) == ("local", "external", False, [])
    cs = runtime.resolve({"CODESPACES": "true", "AGENT_API_KEY": KEY, "SEARXNG_SECRET": "s" * 40})
    assert (cs.app_env, cs.model_mode, cs.lab_llm, cs.errors) == ("codespaces", "external", False, [])
    # Codespaces の Private のポートは GitHub のログインが守るので、画面の鍵は要らない
    keyless = runtime.resolve({"CODESPACES": "true", "SEARXNG_SECRET": "s" * 40})
    assert (keyless.app_env, keyless.errors) == ("codespaces", [])


def test_codespaces_ignores_a_lab_url_and_needs_the_keys():
    rt = runtime.resolve({"CODESPACES": "true", "VL_BASE_URL": "http://llm.lab.example/v1"})
    assert not rt.lab_llm and any("VL_BASE_URL は使いません" in w for w in rt.warnings)
    assert not any("AGENT_API_KEY" in e for e in rt.errors) and any("SEARXNG_SECRET" in e for e in rt.errors)
    assert any("短すぎ" in e for e in runtime.resolve({"APP_ENV": "codespaces", "AGENT_API_KEY": "short"}).errors)
    assert any("短すぎ" in e for e in runtime.resolve({"CODESPACES": "true", "AGENT_API_KEY": "short"}).errors)


def test_a_key_is_still_needed_where_no_login_guards_the_entrance():
    """研究室の入口（Caddy）と、Codespaces の外で APP_ENV=codespaces にしたときは、鍵がないと止める。"""
    for env in ({"APP_ENV": "lab", "SEARXNG_SECRET": "s" * 40},
                {"APP_ENV": "codespaces", "SEARXNG_SECRET": "s" * 40},
                {"APP_ENV": "lab", "CODESPACES": "true", "SEARXNG_SECRET": "s" * 40}):
        assert any("AGENT_API_KEY が要ります" in e for e in runtime.resolve(env).errors), env


@pytest.mark.parametrize("env, needle", [
    ({"MODEL_MODE": "lab"}, "VL_BASE_URL"),
    ({"MODEL_MODE": "lab", "VL_BASE_URL": "http://<server-ip>:<port>/v1"}, "例の値"),
    ({"MODEL_MODE": "hybrid", "VL_BASE_URL": "llm:8080"}, "http://"),
    ({"MODEL_MODE": "cloud"}, "MODEL_MODE=cloud"),
    ({"APP_ENV": "prod"}, "APP_ENV=prod"),
    ({"HUB_PORT": "abc"}, "HUB_PORT"),
])
def test_wrong_settings_are_explained(env, needle):
    rt = runtime.resolve(env)
    assert not rt.ok and any(needle in e for e in rt.errors), rt.errors


def test_the_model_gateway_refuses_to_start_on_a_model_error_and_drops_the_lab_url_otherwise():
    with pytest.raises(SystemExit, match="VL_BASE_URL"):
        runtime.apply_model_mode({"MODEL_MODE": "lab"})
    env = {"MODEL_MODE": "external", "VL_BASE_URL": "http://llm.lab.example/v1"}
    assert not runtime.apply_model_mode(env).lab_llm and "VL_BASE_URL" not in env
    env = {"VL_BASE_URL": "http://llm.lab.example/v1"}
    assert runtime.apply_model_mode(env).lab_llm and env["VL_BASE_URL"]
    # 鍵などモデル以外の誤りでは窓口を止めない（画面の 403 と doctor.sh が知らせる）
    assert runtime.apply_model_mode({"APP_ENV": "codespaces"}).model_mode == "external"


def test_cli_reports_in_japanese(capsys, monkeypatch):
    for k in ("APP_ENV", "MODEL_MODE", "CODESPACES", "VL_BASE_URL", "AGENT_API_KEY", "SEARXNG_SECRET", "LAB_HOST", "HUB_PORT"):
        monkeypatch.setenv(k, "")
    monkeypatch.setenv("MODEL_MODE", "lab")
    assert runtime.main([]) == 1
    assert "誤り: MODEL_MODE=lab には VL_BASE_URL" in capsys.readouterr().out


def _gateway(monkeypatch, tmp_path, env: dict, upstream=None):
    for k in ("APP_ENV", "MODEL_MODE", "CODESPACES", "VL_BASE_URL"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("MODELS_CONFIG", REPO_MODELS)
    monkeypatch.setenv("MODEL_KEYS_FILE", str(tmp_path / "keys.json"))
    monkeypatch.setenv("MODEL_SPEND_FILE", str(tmp_path / "spend.json"))
    monkeypatch.setenv("MODEL_CALL_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("MODEL_GATEWAY_KEY", "")
    sent = []
    import agenthub.modelgw.app as mg
    real = mg.create_app
    http = httpx.Client(transport=httpx.MockTransport(upstream or (lambda r: sent.append(str(r.url)) or httpx.Response(503))))
    monkeypatch.setattr(mg, "create_app", lambda: real(http_client=http))
    from research_agent.model_gateway import create_app
    return TestClient(create_app()), sent


def test_external_mode_starts_with_the_repo_models_toml_and_no_lab_url(monkeypatch, tmp_path):
    c, sent = _gateway(monkeypatch, tmp_path, {"CODESPACES": "true", "VL_BASE_URL": "http://llm.lab.example:8080/v1"})
    listed = c.get("/v1/models").json()
    assert listed["data"] == [] and listed["default"] == ""                  # lab-qwen は読み込まない
    for role in ("decide", "extract", "vision", "report", "chat"):          # V1・V2・チャットのどの役割も
        r = c.post("/v1/chat/completions", json={"model": f"role:{role}", "messages": [{"role": "user", "content": "x"}]})
        assert r.status_code == 503 and "モデルを設定する" in r.json()["detail"]
    assert c.get("/health").json()["models"] == {}
    assert sent == []                                                       # 研究室にも外部にも送っていない


def test_hybrid_mode_keeps_the_lab_model_and_does_not_fall_back_when_it_is_down(monkeypatch, tmp_path):
    sent = []

    def lab_down(r: httpx.Request) -> httpx.Response:
        sent.append(r.url.host)
        raise httpx.ConnectError("VPN が切れている", request=r)
    c, _ = _gateway(monkeypatch, tmp_path, {"VL_BASE_URL": "http://llm.lab.example:8080/v1"}, upstream=lab_down)
    listed = c.get("/v1/models").json()
    assert listed["default"] == "lab-qwen" and [m["id"] for m in listed["data"]] == ["lab-qwen"]
    import agenthub.llm as llm
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)                 # やり直しの待ちを飛ばす
    r = c.post("/v1/chat/completions", json={"model": "role:report", "messages": [{"role": "user", "content": "x"}]})
    assert r.status_code == 503 and r.json()["x_model_id"] == "lab-qwen"   # 外部の API には回さない
    assert set(sent) == {"llm.lab.example"}


def test_agents_explain_a_missing_model_instead_of_the_vpn(monkeypatch):
    from research_agent.tools import http as http_tools

    class R:
        def __init__(self, v):
            self.v = v

        def json(self):
            return self.v
    s = Settings("http://model-gateway:8000/v1", "default", "k", "", llm_gateway=True)
    monkeypatch.setattr(http_tools, "get", lambda *a, **k: R({"ok": True, "default": "", "models": {}}))
    model, check = model_status.model_check(s)
    assert model == "" and not check["ok"] and check["hint"] == model_status.NO_MODEL
    monkeypatch.setattr(http_tools, "get", lambda *a, **k: R({"ok": True, "default": "a", "models": {"a": {"ok": False, "external": True, "model": "claude"}}}))
    assert model_status.model_check(s)[1]["hint"] == model_status.HINT_EXTERNAL
    monkeypatch.setattr(http_tools, "get", lambda *a, **k: R({"ok": True, "default": "a", "models": {"a": {"ok": False, "model": "qwen"}}}))
    assert "VPN" in model_status.model_check(s)[1]["hint"]

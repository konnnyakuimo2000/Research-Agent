"""画面のプラグイン（docs/oss_webui_design.md 5.3・P4）: エージェントが ui_dir の plugin.js を配り、名乗りの ui.plugin に書く。
ゲートウェイはそれを /plugins/{agent}/plugin.js で配り（鍵は要らない。取れたものは残して、エージェントが止まっても使う）、
プラグインには本当の鍵の代わりに、アイコンと画像だけに使える鍵を渡す。"""

from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from examples.echo_agent import MANIFEST, EchoRuns
from research_agent.agentkit.service import agent_app, with_plugin
from research_agent.agents import research
from research_agent.gateway.app import create_app
from research_agent.gateway.registry import Registry

JS = b"console.log('plugin')"


def plugin_agent(tmp_path, key=""):
    ui = tmp_path / "ui"
    ui.mkdir(exist_ok=True)
    (ui / "plugin.js").write_bytes(JS)
    (ui / "secret.txt").write_text("no")
    return TestClient(agent_app(MANIFEST, EchoRuns(), lambda: {"checks": {}}, key=key, ui_dir=ui))


def test_the_agent_serves_its_plugin_and_names_it_in_the_manifest(tmp_path):
    agent = plugin_agent(tmp_path, key="svc")
    auth = {"Authorization": "Bearer svc"}
    assert agent.get("/agent/v1/manifest", headers=auth).json()["ui"]["plugin"] == "/agent/v1/ui/plugin.js"
    r = agent.get("/agent/v1/ui/plugin.js", headers=auth)
    assert r.status_code == 200 and r.content == JS and r.headers["content-type"].startswith("text/javascript")
    assert agent.get("/agent/v1/ui/plugin.js").status_code == 401                  # ゲートウェイだけが取る
    assert agent.get("/agent/v1/ui/secret.txt", headers=auth).status_code == 404     # .js と .css だけ
    assert agent.get("/agent/v1/ui/..%2Fui%2Fplugin.js", headers=auth).status_code == 404
    # ビルドしていなければ、名乗りに書かない（画面は共通の図で出す）
    assert "plugin" not in with_plugin({"ui": {"greeting": "hi"}}, tmp_path / "none")["ui"]
    assert with_plugin({"id": "x"}, None) == {"id": "x"}


def test_the_research_agents_name_the_plugin_only_when_it_is_built():
    assert research.PLUGIN_DIR.name == "research" and research.PLUGIN_DIR.parent.name == "ui_plugins"
    m = with_plugin(research.MANIFEST, research.PLUGIN_DIR)
    assert ("plugin" in m["ui"]) == (research.PLUGIN_DIR / "plugin.js").is_file()
    assert m["ui"]["greeting"] == research.MANIFEST["ui"]["greeting"]


def test_the_gateway_serves_the_plugin_without_the_key_and_keeps_a_copy(tmp_path):
    agent = plugin_agent(tmp_path)
    registry = Registry([])
    registry.use_book(tmp_path / "book.json", http=agent)
    gw = TestClient(create_app(registry, runs_dir=tmp_path / "runs", api_key="lab-secret", resume=False, catalog=False))
    registry.add("http://echo.local", http=agent)
    r = gw.get("/plugins/echo/plugin.js")                       # script 要素で読むので鍵は付けられない
    assert r.status_code == 200 and r.content == JS
    assert r.headers["x-content-type-options"] == "nosniff"
    assert (tmp_path / "runs" / ".plugins" / "echo.js").read_bytes() == JS
    assert gw.get("/plugins/nobody/plugin.js").status_code == 404
    assert gw.get("/plugins/.secrets/plugin.js").status_code == 404

    # エージェントが止まっても、前に取ったもので記録を再生できる
    client = registry.get("echo")
    client.http = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(503)))
    assert gw.get("/plugins/echo/plugin.js").content == JS


def test_the_plugin_gets_a_key_that_only_opens_icons_and_images(tmp_path):
    gw = TestClient(create_app(Registry([]), runs_dir=tmp_path, api_key="lab-secret", resume=False, catalog=False))
    assert gw.get("/api/plugins/asset-key").status_code == 401
    key = gw.get("/api/plugins/asset-key", headers={"Authorization": "Bearer lab-secret"}).json()["key"]
    assert key and key != "lab-secret"
    assert gw.get("/api/favicon", params={"host": "", "key": key}).status_code in (200, 204)
    assert gw.get("/api/favicon", params={"host": "", "key": "wrong"}).status_code == 401
    assert gw.get("/api/runs", params={"key": key}).status_code == 401                 # ほかの API には使えない
    assert gw.get("/api/agents", headers={"Authorization": f"Bearer {key}"}).status_code == 401
    # 鍵を求めないゲートウェイでは空
    open_gw = TestClient(create_app(Registry([]), runs_dir=tmp_path / "o", api_key="", resume=False, catalog=False))
    assert open_gw.get("/api/plugins/asset-key").json() == {"key": ""}

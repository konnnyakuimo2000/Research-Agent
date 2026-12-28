"""配備の設定（docker-compose.yml・.devcontainer・scripts/*.sh・.gitignore）。

- compose は、.env が空でも（研究室の LLM の URL なしで）展開できる。必須の印 ${VAR:?} は置かない
  （compose は変数をファイルを合わせる前に展開するので、override では外せないため）
- イメージを作るのは webui だけ（同じイメージを何度も作らない）。ほかはレジストリに取りに行かない
- 画面以外のポートは外に出さない（127.0.0.1 だけ）。ログには上限がある。準備ができたかを確かめられる
- scripts/bootstrap.sh は何度実行しても同じ結果で、すでにある値（鍵）を変えない
- 秘密の値と記録は git に入らない
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CORE = {"webui", "model-gateway", "agent-research", "agent-research-v2", "agent-chat", "searxng"}


def compose_config(tmp_path, env_text: str = "") -> dict:
    if not shutil.which("docker"):
        pytest.skip("docker がない")
    env_file = tmp_path / "empty.env"
    env_file.write_text(env_text, encoding="utf-8")
    clean = {k: v for k, v in os.environ.items() if not re.match(r"(VL_|AGENT_|MODEL_|SEARXNG|APP_ENV|CODESPACES|HUB_|RA_)", k)}
    r = subprocess.run(["docker", "compose", "--env-file", str(env_file), "--profile", "lab", "config", "--format", "json"],
                       cwd=ROOT, capture_output=True, text=True, encoding="utf-8", env=clean, timeout=60)
    if r.returncode != 0 and "Cannot connect" in r.stderr:
        pytest.skip("docker compose を使えない")
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_compose_has_no_required_variables():
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert ":?" not in re.sub(r"#.*", "", text)


def test_compose_expands_with_an_empty_env_and_keeps_the_services(tmp_path):
    cfg = compose_config(tmp_path)
    services = cfg["services"]
    assert CORE | {"open-webui", "caddy"} == set(services)
    built = [n for n, s in services.items() if "build" in s]
    assert built == ["webui"]                                                    # 作るのは 1 回だけ
    image = services["webui"]["image"]
    for n in CORE - {"webui", "searxng"}:
        assert services[n]["image"] == image and services[n].get("pull_policy") == "never"
    assert services["model-gateway"]["environment"]["VL_BASE_URL"] == ""         # ダミーの URL は要らない
    assert "research_agent.model_gateway:create_app" in services["model-gateway"]["command"]
    for n in CORE:
        assert services[n].get("healthcheck"), n
        assert services[n]["logging"]["options"]["max-size"] == "10m", n
    for n, s in services.items():
        for p in s.get("ports", []):
            if n != "caddy":
                assert p.get("host_ip") == "127.0.0.1", (n, p)                    # 既定はこの PC からだけ
    # 内部の通信の名前は前と同じ
    env = services["webui"]["environment"]
    assert env["AGENT_RESEARCH_URL"] == "http://agent-research:8000" and env["MODEL_GATEWAY_URL"] == "http://model-gateway:8000/v1"
    assert "agent" in services["webui"]["networks"]["default"]["aliases"]
    # Open WebUI は研究室の LLM がなければ窓口を使う
    assert services["open-webui"]["environment"]["OPENAI_API_BASE_URLS"].startswith("http://model-gateway:8000/v1;")


def test_compose_keeps_the_lab_values(tmp_path):
    cfg = compose_config(tmp_path, "VL_BASE_URL=http://llm.lab.example:8080/v1\nVL_API_KEY=lab-key\nAGENT_API_KEY=agent-key\n")
    s = cfg["services"]
    assert s["model-gateway"]["environment"]["VL_BASE_URL"] == "http://llm.lab.example:8080/v1"
    # Open WebUI は研究室の LLM へ直接つながず、窓口を通す（MODEL_MODE と費用の上限が効く。再レビュー P1-4）
    assert s["open-webui"]["environment"]["OPENAI_API_BASE_URLS"] == "http://model-gateway:8000/v1;http://webui:8000/v1"
    assert s["open-webui"]["environment"]["OPENAI_API_KEYS"] == "dummy;agent-key"
    assert "lab-key" not in json.dumps(s["open-webui"]["environment"])
    assert s["webui"]["ports"][0]["published"] == "8100"
    assert s["webui"]["volumes"][0]["source"].replace("\\", "/").endswith("/runs")



def test_open_webui_does_not_reach_the_lab_llm_in_external_mode(tmp_path):
    cfg = compose_config(tmp_path, "MODEL_MODE=external\nVL_BASE_URL=http://llm.lab.example:8080/v1\nVL_API_KEY=lab-key\n"
                                   "MODEL_GATEWAY_KEY=gw-key\nAGENT_API_KEY=agent-key\nMODEL_PRICE_LOOKUP=off\n")
    s = cfg["services"]
    owui = s["open-webui"]["environment"]
    assert owui["OPENAI_API_BASE_URLS"] == "http://model-gateway:8000/v1;http://webui:8000/v1"
    assert owui["OPENAI_API_KEYS"] == "gw-key;agent-key"                       # 窓口の鍵で入る
    assert "llm.lab.example" not in json.dumps(owui) and "lab-key" not in json.dumps(owui)
    assert owui["TASK_MODEL_EXTERNAL"] == ""                                    # 研究室のモデル名を決め打ちしない
    mg = s["model-gateway"]["environment"]
    assert mg["MODEL_MODE"] == "external" and mg["MODEL_PRICE_LOOKUP"] == "off"   # 窓口に届く


def test_open_webui_can_still_be_pointed_at_another_llm(tmp_path):
    cfg = compose_config(tmp_path, "OPENWEBUI_LLM_URL=http://other.example/v1\nOPENWEBUI_LLM_KEY=other-key\n"
                                   "OPENWEBUI_TASK_MODEL=small\nMODEL_GATEWAY_KEY=gw-key\n")
    owui = cfg["services"]["open-webui"]["environment"]
    assert owui["OPENAI_API_BASE_URLS"] == "http://other.example/v1;http://webui:8000/v1"
    assert owui["OPENAI_API_KEYS"] == "other-key;dummy" and owui["TASK_MODEL_EXTERNAL"] == "small"


def test_devcontainer_uses_docker_in_docker_and_private_ports():
    raw = (ROOT / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8")
    dc = json.loads(re.sub(r"^\s*//.*$", "", raw, flags=re.M))
    assert any("docker-in-docker" in f for f in dc["features"])
    assert dc["forwardPorts"] == [8100]
    assert "visibility" not in raw                                           # Public にしない
    assert dc["otherPortsAttributes"]["onAutoForward"] == "ignore"
    for hook in ("post-create.sh", "post-start.sh"):
        assert (ROOT / ".devcontainer" / hook).exists()


def test_secrets_and_records_are_ignored_by_git():
    if not shutil.which("git"):
        pytest.skip("git がない")
    paths = [".env", ".env.restored", "runs/x", "runs/.secrets/model_keys.json", "backups/a.tar.gz",
             "runs.restoring-20261228-000000/gateway.sqlite", "runs.before-restore-20261228-000000/gateway.sqlite",
             "data/.secrets/model_keys.json"]
    r = subprocess.run(["git", "check-ignore", *paths], cwd=ROOT, capture_output=True, text=True)
    assert set(r.stdout.split()) == set(paths)
    r = subprocess.run(["git", "check-ignore", ".env.example"], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 1                                                 # 例は入れる
    docker = (ROOT / ".dockerignore").read_text(encoding="utf-8").split()
    assert {"runs", "runs.*", "**/.secrets", ".env", ".env.*", "backups"} <= set(docker)   # イメージにも入れない


def _bash():
    bash = shutil.which("bash")
    if not bash or "\\system32\\" in os.path.normcase(bash):                 # Windows の WSL の bash は別の環境（大文字小文字は問わない）
        git = shutil.which("git")
        cand = Path(git).resolve().parents[1] / "bin" / "bash.exe" if git else None
        bash = str(cand) if cand and cand.exists() else None
    if not bash:
        pytest.skip("bash がない")
    return bash


def test_bootstrap_env_is_idempotent_and_never_changes_existing_values(tmp_path):
    bash = _bash()
    env_file, data = tmp_path / "test.env", tmp_path / "data"
    env = {**{k: v for k, v in os.environ.items() if k not in ("AGENT_API_KEY", "APP_ENV", "SEARXNG_SECRET")},
           "RA_ENV_FILE": str(env_file).replace("\\", "/"), "RA_DATA_DIR": str(data).replace("\\", "/"),
           "CODESPACES": "true"}

    def run():
        r = subprocess.run([bash, "scripts/bootstrap.sh", "--env-only"], cwd=ROOT, env=env, capture_output=True,
                           text=True, encoding="utf-8", timeout=60)
        assert r.returncode == 0, r.stderr + r.stdout
        return dict(re.findall(r"^([A-Z_]+)=(.*)$", env_file.read_text(encoding="utf-8"), flags=re.M))
    first = run()
    assert first["APP_ENV"] == "codespaces" and first["VL_BASE_URL"] == ""
    assert len(first["SEARXNG_SECRET"]) == 64
    assert first["AGENT_API_KEY"] == ""                                      # Codespaces は鍵を作らない（入力を求めない）
    assert (data / ".secrets").is_dir() and (data / "agent-research-v2").is_dir()
    second = run()
    assert second == first                                                   # 2 回目は何も変えない（鍵も同じ）
    env_file.write_text(env_file.read_text(encoding="utf-8").replace(first["SEARXNG_SECRET"], "mine") + "EXTRA=1\n",
                        encoding="utf-8")
    third = run()
    assert third["SEARXNG_SECRET"] == "mine" and third["EXTRA"] == "1" and third["AGENT_API_KEY"] == first["AGENT_API_KEY"]


def test_bootstrap_uses_a_codespaces_secret_instead_of_writing_a_key(tmp_path):
    bash = _bash()
    env_file = tmp_path / "test.env"
    env = {**os.environ, "RA_ENV_FILE": str(env_file).replace("\\", "/"), "RA_DATA_DIR": str(tmp_path / "d").replace("\\", "/"),
           "CODESPACES": "true", "AGENT_API_KEY": "from-the-codespaces-secret-0123456789"}
    r = subprocess.run([bash, "scripts/bootstrap.sh", "--env-only"], cwd=ROOT, env=env, capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    text = env_file.read_text(encoding="utf-8")
    assert "from-the-codespaces-secret" not in text                          # 環境変数の鍵をファイルに写さない
    assert re.search(r"^AGENT_API_KEY=$", text, flags=re.M)
    assert "from-the-codespaces-secret" not in r.stdout                      # 出力にも出さない


def test_bootstrap_makes_a_key_for_the_lab_entrance(tmp_path):
    """研究室の入口（APP_ENV=lab）は誰でも届くので、鍵を作る。2 回目は同じ鍵のまま。"""
    bash = _bash()
    env_file = tmp_path / "lab.env"
    env_file.write_text("APP_ENV=lab\n", encoding="utf-8")
    env = {**{k: v for k, v in os.environ.items() if k not in ("AGENT_API_KEY", "APP_ENV", "SEARXNG_SECRET", "CODESPACES")},
           "RA_ENV_FILE": str(env_file).replace("\\", "/"), "RA_DATA_DIR": str(tmp_path / "d").replace("\\", "/")}

    def run():
        r = subprocess.run([bash, "scripts/bootstrap.sh", "--env-only"], cwd=ROOT, env=env, capture_output=True,
                           text=True, encoding="utf-8", timeout=60)
        assert r.returncode == 0, r.stderr + r.stdout
        return dict(re.findall(r"^([A-Z_]+)=(.*)$", env_file.read_text(encoding="utf-8"), flags=re.M))
    first = run()
    assert first["APP_ENV"] == "lab" and len(first["AGENT_API_KEY"]) == 64
    assert run()["AGENT_API_KEY"] == first["AGENT_API_KEY"]


def test_compose_trusts_the_login_only_inside_codespaces():
    """画面が鍵なしで転送を通すのは、GitHub が CODESPACES=true を入れたときだけ（研究室では空のまま）。"""
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "HUB_TRUST_PROXY_LOGIN: ${CODESPACES:-}" in text
    assert text.count("HUB_TRUST_PROXY_LOGIN") == 1

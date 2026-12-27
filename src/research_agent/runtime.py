"""実行の形（どこで動かすか・どのモデルを使うか）と、設定の確かめ。

    uv run python -m research_agent.runtime          # 設定を確かめる（誤りがあれば終了コード 1）
    docker compose run --rm --no-deps model-gateway python -m research_agent.runtime   # コンテナの中の値で

APP_ENV（どこで動かすか）
    local       この PC（Windows + Docker Desktop・Linux + Docker）。既定
    codespaces  GitHub Codespaces。CODESPACES=true なら既定でこれ
    lab         研究室で共有する（Caddy の HTTPS の入口・研究室の LLM）

MODEL_MODE（どのモデルを使うか）
    external    外部の API（Anthropic・OpenAI・Gemini・OpenRouter）と、画面から足したローカルのサーバーだけ。
                研究室の LLM（config/models.toml の lab-qwen）は読み込まず、通信もしない。VL_BASE_URL は要らない
    lab         研究室の LLM を使う。VL_BASE_URL が必須（なければ窓口が起動しない）
    hybrid      研究室の LLM があれば使い、画面から足した外部の API も使う（前からの動き）。
                VL_BASE_URL がなければ研究室の LLM は外す
    既定: codespaces なら external。それ以外は VL_BASE_URL があれば hybrid（前と同じ）、なければ external

どのモードでも、研究室の LLM が使えないときに外部の API（有料）へ黙って回すことはしない（窓口は既定のモデルが
使えなければ断る。agenthub.modelgw）。外部のモデルを使うのは、画面で選んだとき・既定にしたときだけ。

設定の優先順位（上が強い）
    1. 実行時の環境変数（GitHub Codespaces の Secrets も、Codespace の中では環境変数として渡る）
    2. .env（docker compose が読む。Python は load_dotenv で読み、すでにある環境変数は上書きしない）
    3. 設定ファイル（config/models.toml・agents.toml など。接続先・鍵は *_env で環境変数から読む）
    4. 安全な既定値（このファイルと docker-compose.yml の ${VAR:-既定}）
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from urllib.parse import urlparse

APP_ENVS = ("local", "codespaces", "lab")
MODEL_MODES = ("external", "lab", "hybrid")
PLACEHOLDER_SECRETS = {"", "change-me", "changeme", "dummy"}
MIN_KEY_LENGTH = 16


@dataclass
class Runtime:
    app_env: str
    model_mode: str
    lab_llm: bool                                    # 研究室の LLM（VL_BASE_URL）を使うか
    errors: list[str] = field(default_factory=list)  # 起動・利用を止めるべき誤り
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _get(env: Mapping[str, str], name: str) -> str:
    return str(env.get(name, "") or "").strip()


def _bad_url(url: str) -> str:
    """URL の形の誤り（なければ空）。"""
    if "<" in url or ">" in url:
        return "例の値（<server-ip> など）のままです"
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        return "http:// か https:// で始まる URL にしてください"
    return ""


def resolve(env: Mapping[str, str] | None = None) -> Runtime:
    """環境変数から実行の形を決め、足りない・誤った設定を集める（何も変えない）。"""
    env = os.environ if env is None else env
    errors: list[str] = []
    warnings: list[str] = []

    app_env = _get(env, "APP_ENV").lower() or ("codespaces" if _get(env, "CODESPACES").lower() == "true" else "local")
    if app_env not in APP_ENVS:
        errors.append(f"APP_ENV={app_env} は使えません（{' / '.join(APP_ENVS)} のどれか）")
        app_env = "local"

    vl = _get(env, "VL_BASE_URL")
    mode = _get(env, "MODEL_MODE").lower()
    if not mode:
        mode = "external" if app_env == "codespaces" else ("hybrid" if vl else "external")
    if mode not in MODEL_MODES:
        errors.append(f"MODEL_MODE={mode} は使えません（{' / '.join(MODEL_MODES)} のどれか）")
        mode = "external"

    lab_llm = False
    if mode == "external":
        if vl:
            warnings.append("MODEL_MODE=external なので VL_BASE_URL は使いません（研究室の LLM には送りません）")
    else:
        why = _bad_url(vl) if vl else ""
        if not vl and mode == "lab":
            errors.append("MODEL_MODE=lab には VL_BASE_URL（研究室の LLM の URL。例 http://<サーバー>:<ポート>/v1）が要ります")
        elif not vl:
            warnings.append("VL_BASE_URL がないので研究室の LLM は使いません。画面の 設定 › モデル から足してください")
        elif why:
            errors.append(f"VL_BASE_URL: {why}")
        else:
            lab_llm = True

    key = _get(env, "AGENT_API_KEY")
    in_codespaces = _get(env, "CODESPACES").lower() == "true"
    # 研究室の入口（Caddy）は誰でも届くので鍵が要る。Codespaces の Private のポートは GitHub のログインが守るので要らない
    # （docker-compose.yml の HUB_TRUST_PROXY_LOGIN）。Codespaces の外で APP_ENV=codespaces にしたときは守りがないので要る
    needs_key = app_env == "lab" or (app_env == "codespaces" and not in_codespaces)
    if needs_key and not key:
        errors.append(f"APP_ENV={app_env} では AGENT_API_KEY が要ります（転送・HTTPS の入口を通る API は鍵がないと断ります）。"
                      " scripts/bootstrap.sh が作ります")
    elif key and app_env in ("codespaces", "lab") and len(key) < MIN_KEY_LENGTH:
        errors.append(f"AGENT_API_KEY が短すぎます（{MIN_KEY_LENGTH} 文字以上のランダムな文字列にしてください）")
    secret = _get(env, "SEARXNG_SECRET")
    if secret.lower() in PLACEHOLDER_SECRETS:
        (errors if app_env != "local" else warnings).append(
            "SEARXNG_SECRET が未設定か例の値です（scripts/bootstrap.sh が作ります）")
    if app_env == "lab" and not _get(env, "LAB_HOST"):
        warnings.append("APP_ENV=lab で LAB_HOST がありません（Caddy の入口は localhost だけになります）")
    for name in ("HUB_PORT",):
        v = _get(env, name)
        if v and not (v.isdigit() and 0 < int(v) < 65536):
            errors.append(f"{name}={v} はポートの番号ではありません")
    return Runtime(app_env, mode, lab_llm, errors, warnings)


def apply_model_mode(env: dict | None = None) -> Runtime:
    """モデルの窓口を起動する前に呼ぶ。研究室の LLM を使わないモードでは VL_BASE_URL を消す
    （config/models.toml の lab-qwen は requires_env = ["VL_BASE_URL"] なので、読み込まれず通信もしない）。
    モデルについての誤り（lab なのに VL_BASE_URL がないなど）があれば、日本語の理由で止める。"""
    env = os.environ if env is None else env
    rt = resolve(env)
    model_errors = [e for e in rt.errors if "VL_BASE_URL" in e or "MODEL_MODE" in e]
    if model_errors:
        raise SystemExit("モデルの設定に誤りがあります:\n  - " + "\n  - ".join(model_errors))
    if not rt.lab_llm:
        env.pop("VL_BASE_URL", None)
    return rt


def report(rt: Runtime) -> str:
    lines = [f"APP_ENV={rt.app_env}  MODEL_MODE={rt.model_mode}  研究室の LLM: {'使う' if rt.lab_llm else '使わない'}"]
    lines += [f"誤り: {e}" for e in rt.errors] + [f"注意: {w}" for w in rt.warnings]
    if rt.ok and not rt.warnings:
        lines.append("設定に問題はありません")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    from research_agent import config  # noqa: F401 - .env を読む（すでにある環境変数は上書きしない）
    rt = resolve()
    print(json.dumps(asdict(rt), ensure_ascii=False) if "--json" in argv else report(rt))
    return 0 if rt.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

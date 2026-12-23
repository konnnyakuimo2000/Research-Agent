"""テストの前に、エージェントが使う環境が動いているかを確かめる。

使い方:
    uv run scripts/check_env.py

確かめること:
    1. Docker のエンジンと、コンテナ（open-webui, searxng）が動いているか
    2. SearXNG が検索結果を返すか。結果が検索語と関係のあるものか（応答しない検索エンジンも表示する）
    3. 研究室の LLM サーバーにモデルがあり、短い応答を返すか（研究室の LLM を使う MODEL_MODE のときだけ。
       外部の API だけのとき（Codespaces など）は確かめず、研究室にも送らない。有料の API も呼ばない）
    4. Wikidata の API に接続できるか
Codespaces（APP_ENV=codespaces）では Open WebUI は既定で動かさないので、止まっていても NG にしない。

すべて OK なら終了コード 0、どれかが NG なら 1 を返す。
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from collections.abc import Callable

import httpx

from research_agent import runtime
from research_agent.config import USER_AGENT, load_settings
from research_agent.llm import LLM

CONTAINERS = ("open-webui", "searxng")
PROJECT = "research-agent"   # docker compose -p research-agent で動かしている（フォルダー名とは違う）


def check_docker() -> str:
    try:
        out = subprocess.run(["docker", "compose", "-p", PROJECT, "ps", "--format", "json"], capture_output=True, text=True,
                             timeout=30)
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"docker コマンドを実行できない（{type(e).__name__}）") from e
    if out.returncode != 0:
        raise RuntimeError("Docker のエンジンに接続できない（Docker Desktop が止まっている可能性）")
    lines = [json.loads(line) for line in out.stdout.splitlines() if line.strip()]
    running = {c["Service"]: c["State"] for c in lines}
    need = CONTAINERS if runtime.resolve().app_env != "codespaces" else ("searxng",)
    stopped = [name for name in need if running.get(name) != "running"]
    if stopped:
        raise RuntimeError(f"止まっているコンテナ: {', '.join(stopped)}（docker compose up -d で起動）")
    return ", ".join(f"{k}={v}" for k, v in running.items())


# 検索の質を見る言葉と、関係のある結果の題名・抜粋に出てくるはずの言葉。よく検索される言葉（「富士山」）は、
# 壊れた検索エンジンでも正しい結果を返すことがあるので、少しだけ珍しい言葉にする（2026-12-19: Bing が「奥穂高岳 標高」に
# YouTube を、「京都大学 総長」に Google 翻訳を返していたのに、件数だけを見ていたので [OK] になっていた）
QUALITY_QUERIES = (("奥穂高岳 標高", "穂高"), ("京都大学 総長", "京都大学"))


def check_searxng(base_url: str) -> str:
    def search(q: str) -> dict:
        r = httpx.get(f"{base_url}/search", params={"q": q, "format": "json"}, headers={"User-Agent": USER_AGENT}, timeout=60)
        r.raise_for_status()
        return r.json()

    data = search("水星")
    n = len(data.get("results", []))
    bad = [e[0] if isinstance(e, list) else e for e in data.get("unresponsive_engines", [])]
    if n == 0:
        raise RuntimeError(f"検索結果が 0 件（応答しないエンジン: {data.get('unresponsive_engines')}）")
    for q, word in QUALITY_QUERIES:
        results = search(q).get("results", [])[:8]
        hits = sum(word in f"{x.get('title', '')} {x.get('content', '')}" for x in results)
        if hits * 3 < len(results) or not results:
            top = " / ".join(x.get("title", "")[:20] for x in results[:3])
            raise RuntimeError(f"「{q}」の結果 {len(results)} 件のうち、関係のあるものが {hits} 件しかない（検索エンジンの不調。"
                               f"上位: {top}）。応答しないエンジン: {', '.join(bad) or 'なし'}")
    return f"{n} 件、結果の質も確認" + (f"（応答しないエンジン: {', '.join(bad)}）" if bad else "")


def check_llm() -> str:
    rt = runtime.resolve()
    if not rt.lab_llm:
        return f"確かめない（MODEL_MODE={rt.model_mode}。研究室の LLM は使わない）"
    settings = load_settings()
    r = httpx.get(f"{settings.llm_base_url}/models", timeout=15)
    r.raise_for_status()
    ids = [m["id"] for m in r.json().get("data", [])]
    if settings.llm_model not in ids:
        raise RuntimeError(f"モデル {settings.llm_model} がない（あるもの: {ids}）")
    started = time.perf_counter()
    text = LLM(settings).chat_text("短く答える。", "「OK」とだけ返して", temperature=0)
    return f"{settings.llm_model} が応答（{time.perf_counter() - started:.1f} 秒）: {text.strip()[:20]}"


def check_wikidata() -> str:
    r = httpx.get("https://www.wikidata.org/w/api.php",
                  params={"action": "wbsearchentities", "search": "水星", "language": "ja", "format": "json"},
                  headers={"User-Agent": USER_AGENT}, timeout=30)
    r.raise_for_status()
    return f"{len(r.json().get('search', []))} 件"


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    import os
    settings = load_settings() if (os.getenv("MODEL_GATEWAY_URL") or os.getenv("VL_BASE_URL")) else None
    searxng = settings.searxng_url if settings else os.getenv("SEARXNG_URL", "http://localhost:8888")
    checks: list[tuple[str, Callable[[], str]]] = [
        ("Docker", check_docker),
        ("SearXNG", lambda: check_searxng(searxng)),
        ("LLM サーバー", check_llm),
        ("Wikidata", check_wikidata),
    ]
    ok = True
    for name, fn in checks:
        try:
            print(f"[OK] {name}: {fn()}")
        except Exception as e:  # noqa: BLE001 - どんな失敗も NG として表示する
            ok = False
            print(f"[NG] {name}: {e}")
    print("\n環境は使える状態です" if ok else "\n使えないものがあります。直してからテストしてください")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

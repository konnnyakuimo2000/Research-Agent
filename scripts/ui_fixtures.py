"""画面のテストに使う V2.0 の記録を作る: 偽物の LLM・検索・ページ（tests/v2）でグラフを最後まで動かし、出たイベントを契約の形で残す。

    uv run python scripts/ui_fixtures.py        # webui/e2e/fixtures/*.json を作り直す

イベントの形を変えたら作り直す（手で書いた見本だと、エージェントが実際に出すものとずれても気づけないため）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "tests" / "v2")]

import test_graph as G  # noqa: E402
import test_multi as M  # noqa: E402
import test_stages as S  # noqa: E402

from research_agent.agentkit import protocol  # noqa: E402
from research_agent.agents.research_v2 import named  # noqa: E402
from research_agent.v2 import telemetry  # noqa: E402
from research_agent.v2.graph import build_graph  # noqa: E402

OUT = ROOT / "webui" / "e2e" / "fixtures"


def save(name: str, request: str, events: list[dict], state: dict) -> None:
    flat = [{"type": "run.start", "request": request}, *events, {"type": "run.end", "report": state["answer"]}]
    rows = []
    for i, e in enumerate(flat, 1):
        env = protocol.to_v1({**named({k: v for k, v in e.items() if k != "wall"}), "seq": i, "t": i * 2}, "")
        rows.append({k: env[k] for k in ("type", "task_id", "data")})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{name}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=0) + "\n", encoding="utf-8", newline="\n")
    print(f"{name}: {len(rows)} events")


def offline():
    """外の Wikidata・データベースを引かない（tests/conftest.py と同じ。偽物の対象の ID は、本物では別の項目を指す）。"""
    from contextlib import ExitStack
    stack = ExitStack()
    for name, value in (("databases.lookup", ([], [], [])), ("wikimedia.official_sites", []), ("wikimedia.summary_for_entity", None)):
        stack.enter_context(patch(f"research_agent.agent.nodes.{name}", return_value=value))
    return stack


def main() -> None:
    telemetry.install()
    with offline():
        record()


def record() -> None:
    request = "東京タワーの高さ"
    with G._patches([G.TOWER]):
        events, _, s = G._run(build_graph(G.SETTINGS, G.FakeLLM()), {"request": request, "settings": {"images": False}}, "s")
    save("single", request, events, s)
    request = "はやぶさとはやぶさ2の打ち上げ年と目的を比べて"
    with M._patches():
        events, _, s = G._run(build_graph(G.SETTINGS, M.MultiLLM()), {"request": request, "settings": {"images": False}}, "c")
    save("compare", request, events, s)
    request = "2020年以降に設立された宇宙ベンチャーを2社挙げて事業を調べて"
    events, _, s, _ = S.World(S.VENTURES, S.FIND, CONDITION_SYSTEM=S._condition).run(request, "e")
    save("enumerate", request, events, s)
    request = "iPS細胞の発見者が所属する研究所はどこ"
    events, _, s, _ = S.World(S.IPS, S.CHAIN, BIND_SYSTEM=S._bind).run(request, "h")
    save("chain", request, events, s)


if __name__ == "__main__":
    main()

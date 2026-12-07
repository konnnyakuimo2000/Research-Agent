"""Research-Agent V2.0 のサービス（docs/research_agent_v2_spec.md）。

    uv run uvicorn --factory research_agent.agents.research_v2:create_app --port 8104

実装の段階 S0.5（仕様書 12 章）: V1.0 と並べて切り替えられる「枠」。中身は当面 V1.0 の流れ（`agent/graph.py` の `build_graph`）で、
名乗り（id・名前・版）と、調べた状態の置き場（`runs/agent-research-v2/`）だけが違う。S1 から中身を問いの木・知識グラフに替える。

- 名乗りの能力（`capabilities`）は、実装したものだけを名乗る。ファイル（`files`）・作業（`tasks`）・前の調査（`prior_runs`）は、
  その段階を実装したときに足す（名乗ると、画面が添付のボタンなどを出してしまうため）
- 画面の拡張は当面 `research/v1` だけ（V2.0 の画面の部品 `research/v2` は S5 で足す）
- V2.0 のプロセスでは、作業の中で出るイベントに task_id を付ける仕組みを入れておく（`v2/telemetry.install`。S0）
"""

from __future__ import annotations

from pathlib import Path

from research_agent.agents import research as v1
from research_agent.agentkit.service import agent_app
from research_agent.v2 import telemetry

VERSION = "2.0.0-s0.5"

MANIFEST = {
    **v1.MANIFEST,
    "id": "research-v2", "name": "Research-Agent V2.0", "version": VERSION,
    "description": "問いの木で調べ、知識グラフに貯める調査エージェント（開発中。今は V1.0 と同じ流れで動く）",
}


def create_app(graph=None, settings=None, data_dir: Path | None = None, key: str | None = None):
    from research_agent.config import REPO_ROOT, load_settings

    telemetry.install()
    settings = settings or load_settings()
    if graph is None:
        from research_agent.agent.graph import build_graph
        from research_agent.llm import LLM
        graph = build_graph(settings, LLM(settings))
        data_dir = data_dir or REPO_ROOT / "runs" / "agent-research-v2"
    manager = v1.ResearchRuns(graph, data_dir)
    manager.restore_waiting()
    return agent_app(MANIFEST, manager, lambda: v1.health(settings), key=key)

"""Research-Agent V2.0 のサービス（docs/research_agent_v2_spec.md）。

    uv run uvicorn --factory research_agent.agents.research_v2:create_app --port 8104

実装の段階 S1（仕様書 12 章）: 単一の対象の依頼を、問いの木・行動計画・知識グラフで調べる（`research_agent.v2.graph`）。
実行は V1.0 の Action（包んだ層）で、報告の形は V1.0 と同じ。複数の対象・多段・列挙は S2・S3 で足す。

- 名乗りの能力（`capabilities`）は、実装したものだけを名乗る。ファイル（`files`）・作業（`tasks`）・前の調査（`prior_runs`）は、
  その段階を実装したときに足す（名乗ると、画面が添付のボタンなどを出してしまうため）
- 画面の拡張は当面 `research/v1` だけ。イベントの作業の名前も V1.0 と同じにしてあるので、作業記録は V1.0 の部品で描ける
  （V2.0 の画面の部品 `research/v2` は S5 で足す）。V2.0 だけのイベント（問いの木・行動計画・知識グラフ）は、今の画面では
  Graph（知識グラフ）と詳細の欄に出る
- 結果には、V1.0 の成果物に足して、問いの木・知識グラフ・行動計画（`research/v2:*`）を入れる
"""

from __future__ import annotations

from pathlib import Path

from langgraph.types import Command

from research_agent.agents import research as v1
from research_agent.agentkit.runs import Cancelled, Done, Run, Waiting
from research_agent.agentkit.service import agent_app
from research_agent.v2 import telemetry
from research_agent.v2.graph import RECURSION_LIMIT

VERSION = "2.0.0-s1"

MANIFEST = {
    **v1.MANIFEST,
    "id": "research-v2", "name": "Research-Agent V2.0", "version": VERSION,
    "description": "問いの木と行動計画で調べ、知識グラフに貯める調査エージェント（開発中。今は単一の対象の依頼）",
}
_STATUS_NODE = {"identify": "search"}   # 状態の一行（V1.0 の progress.describe）に、V1.0 の作業の名前で渡す


def result_of(state: dict) -> dict:
    """V1.0 の結果（報告と research/v1 の成果物）に、V2.0 の問いの木・知識グラフ・行動計画を足す（仕様書 7.2）。"""
    out = v1.result_of(state)

    def art(kind: str, title: str, data: object) -> dict:
        return {"id": kind.split(":")[1], "kind": kind, "title": title, "media_type": "application/json", "data": data}

    out["artifacts"] += [art("research/v2:questions", "問いの木", list((state.get("qtree") or {}).values())),
                         art("research/v2:kg", "知識グラフ", state.get("kg") or {}),
                         art("research/v2:plan", "行動計画", state.get("plan") or {})]
    return out


class ResearchRunsV2(v1.ResearchRuns):
    """V1.0 と同じ依頼の実行（答え待ち・立ち上げ直し・一時停止）。グラフの手数の上限と結果の形だけが違う。"""

    def work(self, run: Run, payload: tuple[str, object]) -> Done | Waiting | Cancelled:
        kind, value = payload
        if kind == "resume":
            if run.checkpoint():
                return Cancelled()
            graph_input = None
        else:
            graph_input = ({"request": run.request, "models": run.models, "budget": run.id, "settings": run.settings}
                           if kind == "start" else Command(resume=value))
        config = {"configurable": {"thread_id": run.thread_id}, "recursion_limit": RECURSION_LIMIT}
        question = ""
        for mode, chunk in self.graph.stream(graph_input, config, stream_mode=["updates", "custom"]):
            if mode == "custom":
                run.recorder.add(chunk)
                continue
            if "__interrupt__" in chunk:
                question = chunk["__interrupt__"][0].value["question"]
            else:
                for node, update in chunk.items():
                    text = v1._describe(_STATUS_NODE.get(node, node), update)
                    if text:
                        run.emit("status", text=text)
            self.save_progress(run)
            if run.checkpoint():
                return Cancelled()
        if question:
            return Waiting(question)
        state = self.graph.get_state(config).values
        run.result = result_of(state)
        self._save(run, state)
        return Done(state.get("answer", ""))


def create_app(graph=None, settings=None, data_dir: Path | None = None, key: str | None = None):
    from research_agent.config import REPO_ROOT, load_settings

    telemetry.install()
    settings = settings or load_settings()
    if graph is None:
        from research_agent.llm import LLM
        from research_agent.v2.graph import build_graph
        graph = build_graph(settings, LLM(settings))
        data_dir = data_dir or REPO_ROOT / "runs" / "agent-research-v2"
    manager = ResearchRunsV2(graph, data_dir)
    manager.restore_waiting()
    return agent_app(MANIFEST, manager, lambda: v1.health(settings), key=key)

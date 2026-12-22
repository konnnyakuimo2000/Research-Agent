"""Research-Agent V2.0 のサービス（docs/research_agent_v2_spec.md）。

    uv run uvicorn --factory research_agent.agents.research_v2:create_app --port 8104

単一の対象・複数の対象の比較・段をたどる依頼・条件に合う対象を探す依頼・ファイルを渡す依頼を、問いの木と行動計画で調べる
（`research_agent.v2.graph`）。実行は V1.0 の Action（包んだ層）で、単一の対象の報告の形は V1.0 と同じ。

- 名乗りの能力（`capabilities`）は、実装したものだけを名乗る。前の調査（`prior_runs`）は S6 で足す
- 画面の拡張は `research/v2`（全体の図・問いの木・行動計画）と `research/v1`（作業の中の図）。イベントの名前は、V2.0 だけのものに
  `research/v2:` を、V1.0 の Action が出すものに `research/v1:` を付けて出す（仕様書 7.1）
- 渡されたファイルは置き場の `files/` に、取り出しの結果と一緒に置く（`tools/files.py`）
- 問いの木と行動計画は、共通の画面のパネル（`panel` イベント。v2/panels.py）でも出す
- 結果には、V1.0 の成果物に足して、問いの木（葉に答えと根拠）・行動計画・比較表（`research/v2:*`）を入れる
"""

from __future__ import annotations

import logging
from pathlib import Path

from langgraph.types import Command

from research_agent.agents import research as v1
from research_agent.agentkit.runs import Cancelled, Done, Run, Waiting
from research_agent.agentkit.service import agent_app
from research_agent.agentkit import protocol
from research_agent.tools import files as file_tools
from research_agent.v2 import files as v2files
from research_agent.v2 import settings as v2settings
from research_agent.v2 import telemetry
from research_agent.v2.panels import PanelMirror
from research_agent.v2.graph import RECURSION_LIMIT

log = logging.getLogger(__name__)

VERSION = "2.0.0-s5"
EXTENSION = "research/v2"
# V2.0 だけのイベント。ほかは V1.0 の Action と同じ形なので research/v1 の名前で出す（V1.0 の画面の部品がそのまま描く）
V2_EVENTS = {"plan", "question.created", "question.update", "question.op", "action_plan", "plan.update", "file.read",
             "compare.table", "value.rejected", "databases.start"}

MANIFEST = {
    **v1.MANIFEST,
    "id": "research-v2", "name": "Research-Agent V2.0", "version": VERSION,
    "description": "問いの木と行動計画で調べる調査エージェント（開発中。対象の比較・段をたどる依頼・条件に合う対象を探す依頼・ファイル）",
    "extensions": [EXTENSION, v1.EXTENSION],
    "capabilities": [*v1.MANIFEST["capabilities"], "tasks", "files"],
    "settings_schema": {"type": "object", "properties": v2settings.SETTINGS},
    "presets": v2settings.PRESETS,
    "files": {"accept": file_tools.ACCEPT, "max_bytes": file_tools.MAX_BYTES, "max_files": file_tools.MAX_FILES,
              "max_total_bytes": file_tools.MAX_TOTAL_BYTES},
}
_STATUS_NODE = {"identify": "search"}   # 状態の一行（V1.0 の progress.describe）に、V1.0 の作業の名前で渡す


def result_of(state: dict) -> dict:
    """V1.0 の結果（報告と research/v1 の成果物）に、V2.0 の問いの木・行動計画を足す（仕様書 7.2）。"""
    out = v1.result_of(state)
    verified = state.get("verified", [])
    for art_ in out["artifacts"]:          # 複数の対象: 事実に作業の id を付ける（7.2）
        if art_["kind"] == "research/v1:facts":
            for i, f in enumerate(art_["data"]):
                f["task_id"] = verified[i].get("task", "") if i < len(verified) else ""
        elif art_["kind"] == "research/v1:sources":
            for src in art_["data"]:
                src.update(v2files.source_fields(src["url"]))

    def art(kind: str, title: str, data: object) -> dict:
        return {"id": kind.split(":")[1], "kind": kind, "title": title, "media_type": "application/json", "data": data}

    out["artifacts"] += [art("research/v2:questions", "問いの木", list((state.get("qtree") or {}).values())),
                         art("research/v2:plan", "行動計画", state.get("plan") or {})]
    if state.get("comparison"):
        out["artifacts"].append(art("research/v2:comparison", "比較表", state["comparison"]))
    return out


def named(event: dict) -> dict:
    """イベントの名前に、拡張の名前を付ける（共通のイベントはそのまま）。渡された資料のページは、サイトの名前を「資料」にする。"""
    type_ = event.get("type", "")
    if "host" in event and file_tools.is_upload(event.get("url", "")):
        event = {**event, "host": v2files.DATABASE}
    if type_ == "report":
        event = {**event, "sources": [{**s, "host": v2files.DATABASE} if file_tools.is_upload(s.get("url", "")) else s
                                      for s in event.get("sources", [])],
                 "db_cited": [d for d in event.get("db_cited", []) if not file_tools.is_upload(d.get("url", ""))]}
    if type_ in protocol.CORE_TYPES or ":" in type_:
        return event
    return {**event, "type": f"{EXTENSION if type_ in V2_EVENTS else v1.EXTENSION}:{type_}"}


class RunFiles(file_tools.FileStore):
    """渡されたファイルの置き場。消すときは、そのファイルを使った依頼の「調べた状態」（<data_dir>/<ID>.json。読んだ資料の本文と
    引用が入っている）も消す。依頼を画面で消したときに、ファイルの中身がどこにも残らないように。"""

    def delete(self, file_id: str) -> None:
        super().delete(file_id)
        if not file_tools.safe_file_id(file_id):
            return
        for path in self.dir.parent.glob("*.json"):
            try:
                if file_id in path.read_text(encoding="utf-8"):
                    path.unlink()
            except OSError:
                log.warning("could not remove %s", path.name)


class ResearchRunsV2(v1.ResearchRuns):
    """V1.0 と同じ依頼の実行（答え待ち・立ち上げ直し・一時停止）。グラフの手数の上限と結果の形だけが違う。"""

    def cleanup(self, run: Run) -> None:
        self.__dict__.get("_panel_mirrors", {}).pop(run.id, None)
        super().cleanup(run)

    def work(self, run: Run, payload: tuple[str, object]) -> Done | Waiting | Cancelled:
        kind, value = payload
        if kind == "resume":
            if run.checkpoint():
                return Cancelled()
            graph_input = None
        else:
            graph_input = ({"request": run.request, "models": run.models, "budget": run.id, "settings": run.settings,
                            "files": list(run.input.get("files") or [])}
                           if kind == "start" else Command(resume=value))
        config = {"configurable": {"thread_id": run.thread_id}, "recursion_limit": RECURSION_LIMIT}
        question = ""
        mirrors = self.__dict__.setdefault("_panel_mirrors", {})
        mirror = mirrors.setdefault(run.id, PanelMirror())   # 問いの木と行動計画を、共通の画面のパネルでも出す
        for mode, chunk in self.graph.stream(graph_input, config, stream_mode=["updates", "custom"]):
            if mode == "custom":
                run.recorder.add(named(chunk))
                for p in mirror.feed(chunk):
                    run.recorder.add(p)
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
    files = RunFiles((data_dir or REPO_ROOT / "runs" / "agent-research-v2") / "files")
    if graph is None:
        from research_agent.llm import LLM
        from research_agent.v2.graph import build_graph
        graph = build_graph(settings, LLM(settings), files=files)
        data_dir = data_dir or REPO_ROOT / "runs" / "agent-research-v2"
    manager = ResearchRunsV2(graph, data_dir)
    manager.restore_waiting()
    return agent_app(MANIFEST, manager, lambda: v1.health(settings), key=key, files=files, ui_dir=v1.PLUGIN_DIR)

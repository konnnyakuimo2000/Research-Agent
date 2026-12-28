"""CLI（research-agent "依頼"）の調査にも、1 回の費用の上限が効く（再レビュー P2-4）。

窓口は調査の id（budget）ごとに費用を数える。CLI は budget を渡していなかったので、上限が効かなかった。
依頼ごとに一意の id を渡し、聞き返しに答えた続きでも同じ id のままにする。
"""

from __future__ import annotations

from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from research_agent import cli


class St(TypedDict, total=False):
    request: str
    budget: str
    answer: str


def graph_that_asks(seen: list[str]):
    def search(state: St) -> dict:
        seen.append(state.get("budget", ""))
        return {}

    def ask(state: St) -> dict:
        reply = interrupt({"question": "どちらですか？"})
        seen.append(state.get("budget", ""))         # 答えた後の続き
        return {"answer": f"{reply} は 333 m"}

    g = StateGraph(St)
    g.add_node("search", search)
    g.add_node("ask_user", ask)
    g.add_edge(START, "search")
    g.add_edge("search", "ask_user")
    g.add_edge("ask_user", END)
    return g.compile(checkpointer=InMemorySaver())


def test_each_cli_run_has_its_own_budget_kept_across_the_answer(tmp_path, monkeypatch, capsys):
    import research_agent.agent.graph as graph_module

    seen: list[str] = []
    monkeypatch.setattr(graph_module, "build_graph", lambda: graph_that_asks(seen))
    monkeypatch.setattr(cli, "REPO_ROOT", tmp_path)
    monkeypatch.setattr("builtins.input", lambda prompt="": "東京")
    assert cli.main(["東京タワーの高さ"]) in (0, None)
    assert cli.main(["東京タワーの高さ"]) in (0, None)              # 同じ秒にもう 1 回
    assert "東京 は 333 m" in capsys.readouterr().out
    first, after_answer, second, _ = seen
    assert first and first == after_answer                              # 答えた続きも同じ調査として数える
    assert second and second != first                                   # 依頼ごとに別
    assert {p.name for p in (tmp_path / "runs").glob("*.events.jsonl")} == {f"{first}.events.jsonl", f"{second}.events.jsonl"}

"""V2.0 の単一の対象の依頼と V1.0 を、同じ偽物の LLM・検索・ページで動かして比べる（仕様書 11.2・S1 の終わりの条件）。

- 報告の節の並びが同じ（G-4: V2.0 でも、単一の対象の依頼は V1.0 と同じ形の報告）
- V2.0 の確かめた事実は V1.0 の事実に含まれ、違いは値の照合で捨てたもの（文の数が引用にない）だけ
- V2.0 のサービスは、V1.0 の成果物に足して問いの木（葉に答え）・行動計画を結果に入れる
"""

from __future__ import annotations

import re
import time

from fastapi.testclient import TestClient

from research_agent.agent.graph import build_graph as build_v1
from research_agent.agents import research_v2
from research_agent.v2 import telemetry as v2_telemetry
from research_agent.v2.graph import build_graph as build_v2

import test_graph as G   # noqa: E402  （tests/v2/test_graph.py の偽物）


class BothLLM(G.FakeLLM):
    """V1.0 の判断（DECIDE_SYSTEM）にも答える。V1.0 の判断は検索を選び、あとは V1.0 のプログラム（guard）が読む順を決める。"""

    def chat_json(self, system, user, schema, temperature=0.2):
        if system is G.prompts.DECIDE_SYSTEM:
            self.calls.append("DECIDE_SYSTEM")
            return {"action": "search", "reason": "調べる", "query": "東京タワー 高さ", "names": ["東京タワー"], "question": ""}
        return super().chat_json(system, user, schema, temperature)


def _headings(report: str) -> list[str]:
    return re.findall(r"^#{1,4} .+$", report, flags=re.M)


def setup_module():
    v2_telemetry.install()


def teardown_module():
    v2_telemetry.uninstall()


def test_v2_writes_the_same_report_sections_as_v1_and_drops_only_value_mismatches():
    request = {"request": "東京タワーの高さ", "settings": {"images": False}}
    with G._patches([G.TOWER]):
        _, _, v1 = G._run(build_v1(G.SETTINGS, BothLLM()), request, "p1")
        _, _, v2 = G._run(build_v2(G.SETTINGS, BothLLM()), request, "p2")
    assert v1["answer"] and v2["answer"]
    assert _headings(v2["answer"]) == _headings(v1["answer"])
    facts = lambda s: {(f["text"], f["source"]) for f in s.get("verified", [])}   # noqa: E731
    assert facts(v2) <= facts(v1)
    assert facts(v1) - facts(v2) == {(f["text"], f["source"]) for f in v2["rejected"]} == {("高さは 334 m", G.W2)}


def test_the_v2_service_returns_v2_artifacts_with_the_v1_ones(tmp_path):
    with G._patches([G.TOWER]):
        app = research_v2.create_app(graph=build_v2(G.SETTINGS, G.FakeLLM()), settings=G.SETTINGS, data_dir=tmp_path, key="")
        c = TestClient(app)
        run_id = c.post("/agent/v1/runs", json={"input": {"text": "東京タワーの高さ"}, "settings": {"images": False}}).json()["run_id"]
        end = time.time() + 10
        while time.time() < end and c.get(f"/agent/v1/runs/{run_id}").json()["status"] != "done":
            time.sleep(0.05)
        result = c.get(f"/agent/v1/runs/{run_id}/result").json()
    kinds = [a["kind"] for a in result["artifacts"]]
    assert kinds[:4] == ["research/v1:facts", "research/v1:sources", "research/v1:images", "research/v1:coverage"]
    assert kinds[4:] == ["research/v2:questions", "research/v2:plan"]
    answers = [a["value"] for q in result["artifacts"][4]["data"] for a in q.get("answers", [])]
    assert "高さは 333 m" in answers
    assert "東京タワーの高さは 333 m" in result["report"]

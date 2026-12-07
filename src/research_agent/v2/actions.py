"""Action: V1.0 の行動を、問いの文脈を受け取り結果を返す、決まった実行役として包む（仕様書 3.2）。

LLM は「どの問いに、どの Action を、どの引数で」を選ぶだけで、取りに行く・照合する・Tier を付けるのはプログラム
（GraphMind-KG で、実行役を LLM に替えると成功率が 96.7% → 20% に落ちた。仕様書 3.10 D-1）。

包み方:
- V1.0 のノードの関数（`Nodes.search` など）は `AgentState` 全体を受けて状態の差分を返す。V2.0 は作業ごとに V1.0 の状態の切れ端
  （`ActionState`。検索した言葉・読んだページ・対象など、V1.0 の Action が次の呼び出しで読む項目）を持ち、Action はそれを受けて差分を当てる。
  V1.0 のファイルは変えない
- 関数として切り出したほうが素直な部品（`tools/`・`tiers.py`）は直接呼ぶ
- どの Action も、使った秒数と失敗を `ActionResult` に入れて返す（選び方と調べ方グラフの学習に使う。仕様書 3.6・3.8）
- 作業の文脈（`telemetry.task`）の中で呼べば、V1.0 の Action が出すイベントに task_id が付く（`telemetry.install()` の後）

`read`（ページから主張を取り出す）は S1 で新しいプロンプト（EXTRACT_CLAIMS）を使う。ここでは取得と Tier（`fetch`）と、
V1.0 の取り出しをそのまま使う `read_v1` を用意する（V1.0 と比べるため・S0.5 の枠のため）。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from research_agent.agent.nodes import Nodes
from research_agent.tiers import page_tier
from research_agent.tools import fetch as fetch_tools
from research_agent.tools import wikimedia

ActionState = dict[str, Any]   # 作業ごとの V1.0 の状態の切れ端（AgentState の一部）

ACTIONS = ("search", "lookup", "official", "fetch", "read_v1", "images", "conflicts")


@dataclass
class ActionResult:
    action: str
    ok: bool = True
    seconds: float = 0.0
    delta: dict = field(default_factory=dict)        # V1.0 の状態の差分（当てた後の切れ端は ActionState に入る）
    pages: dict[str, str] = field(default_factory=dict)   # 見つけたページ（URL → 題）
    reading: list[str] = field(default_factory=list)      # 読む候補（V1.0 の reading_list・priority_urls。Tier の高い順）
    target: dict | None = None                       # 対象（Wikidata の候補）。決まったとき
    candidates: list[dict] = field(default_factory=list)  # 同名の候補
    facts: list[dict] = field(default_factory=list)       # 照合済みの事実（read_v1）
    failures: list[str] = field(default_factory=list)
    value: Any = None                                # Action ごとの値（fetch の Page、official の URL の一覧など）


def merge(state: ActionState, delta: dict) -> ActionState:
    """V1.0 のノードの差分を状態に当てる。trace は LangGraph と同じく足し合わせ、ほかは置き換える。"""
    for k, v in delta.items():
        state[k] = state.get(k, []) + v if k == "trace" else v
    return state


def initial_state(request: str, *, settings: dict | None = None, models: dict | None = None, budget: str = "",
                  target: dict | None = None, clarifications: list[str] | None = None) -> ActionState:
    """作業の V1.0 の状態の切れ端を作る。request は作業の問いの文（V1.0 のプロンプトは state["request"] を読む）。"""
    state: ActionState = {"request": request, "settings": settings or {}, "models": models or {}, "budget": budget,
                          "clarifications": list(clarifications or []), "trace": []}
    if target:
        state["target"] = target
    return state


class Actions:
    """V1.0 の Nodes を包んだ Action の一式。Nodes は V1.0 と同じ設定・LLM で作る（役割ごとのモデルの選び直しもそのまま効く）。"""

    def __init__(self, nodes: Nodes) -> None:
        self.nodes = nodes

    def _run(self, action: str, state: ActionState, fn) -> ActionResult:
        started = time.perf_counter()
        before = list(state.get("failures", []))
        try:
            delta = fn(state)
        except Exception as e:  # noqa: BLE001 - 1 つの Action の失敗で調査を止めない（選び方が別の Action を選ぶ）
            return ActionResult(action, ok=False, seconds=round(time.perf_counter() - started, 2),
                                failures=[f"{action}: {type(e).__name__}: {e}"])
        merge(state, delta)
        res = ActionResult(action, seconds=round(time.perf_counter() - started, 2), delta=delta,
                           failures=[f for f in state.get("failures", []) if f not in before])
        res.ok = not res.failures
        return res

    def search(self, state: ActionState, query: str, names: list[str] | None = None, aspect: str = "",
               site: str = "") -> ActionResult:
        """Web 検索と Wikidata の候補（V1.0 の search）。同名の候補・対象・読む候補も V1.0 の決め方のまま返す。"""
        decision = {"action": "search", "query": query, "names": list(names or []), "aspect": aspect, "site": site}
        res = self._run("search", state, lambda s: self.nodes.search({**s, "decision": decision}))
        d = res.delta
        res.pages = dict(d.get("pages", {}))
        res.reading = list(dict.fromkeys(d.get("priority_urls", []) + d.get("reading_list", [])))
        res.target = d.get("target") or None
        res.candidates = list(d.get("candidates", []))
        return res

    def lookup(self, state: ActionState) -> ActionResult:
        """分野別データベース（V1.0 の _lookup_databases。対象と種類が決まってから）。"""
        if not state.get("target") or not state.get("subject_type"):
            return ActionResult("lookup", ok=False, failures=["lookup: 対象と種類が決まっていない"])
        res = self._run("lookup", state, lambda s: self.nodes._lookup_databases(s))
        res.value = dict(res.delta.get("db_records", {}))
        res.reading = list(res.delta.get("priority_urls", []))
        return res

    def official(self, qid: str) -> ActionResult:
        """公式サイト（Wikidata の P856）。"""
        started = time.perf_counter()
        try:
            urls = wikimedia.official_sites(qid)
        except Exception as e:  # noqa: BLE001
            return ActionResult("official", ok=False, seconds=round(time.perf_counter() - started, 2),
                                failures=[f"official: {type(e).__name__}: {e}"])
        return ActionResult("official", seconds=round(time.perf_counter() - started, 2), value=list(urls),
                            reading=list(urls[:1]))

    def fetch(self, url: str, state: ActionState | None = None) -> ActionResult:
        """ページを取得して本文を取り出す（公開取得・大きさの上限・転送は V1.0 の tools のまま）。Tier は最終の URL で付ける。"""
        started = time.perf_counter()
        page = fetch_tools.fetch_page(url)
        res = ActionResult("fetch", ok=page.ok, seconds=round(time.perf_counter() - started, 2), value=page,
                           failures=[] if page.ok else [f"fetch: {page.reason}"])
        res.pages = {page.source_url: page.title} if page.ok else {}
        res.delta = {"tier": page_tier(page.source_url, state or {})} if page.ok else {}
        return res

    def read_v1(self, state: ActionState) -> ActionResult:
        """V1.0 の read_pages（読む一覧から 4 件を読み、V1.0 のプロンプトで事実を取り出して照合する）。"""
        before = len(state.get("verified", []))
        res = self._run("read_v1", state, lambda s: self.nodes.read_pages(s))
        res.facts = list(state.get("verified", []))[before:]
        return res

    def images(self, state: ActionState) -> ActionResult:
        """画像の探索と確認（V1.0 の find_images）。"""
        res = self._run("images", state, lambda s: self.nodes.find_images(s))
        res.value = list(res.delta.get("images", []))
        return res

    def conflicts(self, state: ActionState) -> ActionResult:
        """出典どうしの食い違い（V1.0 の check_conflicts。文の値に使う。数・日付は KG がプログラムで見る: 仕様書 3.4.3）。"""
        res = self._run("conflicts", state, lambda s: self.nodes.check_conflicts(s))
        res.value = list(res.delta.get("conflicts", []))
        return res

"""V1.0 の Action の中身（agent/nodes.py の Nodes）を、V2.0 で使うために少しだけ変えたもの（V1.0 のファイルは変えない）。

- 報告の本文を書くプロンプト（V1.0 の RESPOND_SYSTEM）に、V2.0 の決まりを足す（v2/prompts.RESPOND_EXTRA）。
  丸め・測った地点の違いだけの数値（富士山の 3775.56 m と 3776 m）を「出典によって値が異なる」と並べていた
- ページを読むとき、1 ページの LLM の失敗（時間切れ・接続できない）で、一緒に読んだページの結果まで捨てない。
  V1.0 は読み取りの出力が読めないときだけを、そのページだけの失敗にしていた。2026-12-16 の本物の環境では、長いページの時間切れで
  一緒に読んだ 3 ページの結果も消えた。失敗したページは「LLM に頼めなかった」として印を付け、後で読み直せるようにする（actions.read_v1）
"""

from __future__ import annotations

import logging

from research_agent.agent import prompts as v1p
from research_agent.agent import telemetry
from research_agent.agent.nodes import Nodes
from research_agent.tiers import page_tier
from research_agent.tools import fetch

log = logging.getLogger(__name__)

LLM_FAILED = "LLM に頼めなかった（あとで読み直す）"


class _V2Prompts:
    """LLM の部品の包み: V1.0 のプロンプトのうち、V2.0 の決まりを足したもの（報告・状態の更新）に替えて頼む。ほかはそのまま。"""

    def __init__(self, llm) -> None:
        self._llm = llm

    def chat_text(self, system: str, user: str, *args, **kwargs):
        from research_agent.v2 import prompts as v2p
        return self._llm.chat_text(v2p.RESPOND_SYSTEM if system is v1p.RESPOND_SYSTEM else system, user, *args, **kwargs)

    def chat_json(self, system: str, user: str, *args, **kwargs):
        from research_agent.v2 import prompts as v2p
        if system is v1p.UPDATE_SYSTEM:                    # 役職で人を指す依頼は、今の人を選ぶ（今日の日付を渡す）
            system, user = v2p.UPDATE_SYSTEM, v2p.with_today(user)
        return self._llm.chat_json(system, user, *args, **kwargs)

    def __getattr__(self, name: str):
        return getattr(self._llm, name)


class V2Nodes(Nodes):
    def _llm(self, role: str, state=None):
        llm = super()._llm(role, state)
        return _V2Prompts(llm) if role in ("report", "extract") else llm

    def _read_one(self, state, url: str, ev: telemetry.Emitter | None = None):
        try:
            return super()._read_one(state, url, ev)
        except Exception as e:  # noqa: BLE001 - このページだけの失敗にする（並べて読んだページの結果を残す）
            log.warning("read_pages: %s: %s", url, e)
            (ev or telemetry.Emitter())("page.done", url=url, title="", base_tier=page_tier(url, state), tier=page_tier(url, state),
                                        tier_reason="", other_entity="", facts=[], dropped=[], features=[], new_terms=[],
                                        error=f"{LLM_FAILED}: {type(e).__name__}")
            return fetch.Page(url, ok=True), [], [], "", {"error": LLM_FAILED}

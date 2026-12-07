"""V2.0 の状態（仕様書 4 章）。

S1（単一の対象）では、V1.0 の状態（AgentState）に V2.0 の項目を足したものを、1 回の調査の状態にする。V1.0 の Action（包んだ層）は
V1.0 の項目（検索した言葉・読んだページ・照合した事実など）を読み書きし、V2.0 の制御は問いの木・知識グラフ・行動計画を読み書きする。
V1.0 の報告（respond）と結果（result_of）も、この状態をそのまま読める。
作業が複数になる S2 からは、作業ごとの V1.0 の状態を分けて持つ（tasks）。
"""

from __future__ import annotations

from research_agent.agent.state import AgentState


class RunState(AgentState, total=False):
    qtree: dict             # 問いの木（v2/qtree.py）
    kg: dict                # 知識グラフ（v2/kg.py）
    plan: dict              # 行動計画（v2/action_plan.py）
    next_step: str          # 選んだ手順の id（decide → act）
    rounds: int             # 選んだ回数
    identify_tries: int     # 対象を決めるための検索の回数
    v2_step: int            # イベントの step の番号（依頼全体で数える。仕様書 7.1）
    kg_seen: int            # 知識グラフに入れ終えた事実の数（verified の先頭から）
    rejected: list[dict]    # 値の照合で捨てた事実（文の数が引用にない）

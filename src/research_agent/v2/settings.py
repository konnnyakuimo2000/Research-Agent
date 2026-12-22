"""V2.0 の依頼ごとの設定（名乗りの settings_schema。仕様書 9 章）。V1.0 の設定（agent/state.py）は変えない。

利用者が変えていない設定は送られてこない（「自動」）。時間とページの数は、そのとき作業の数で広げる（graph.py）。
"""

from __future__ import annotations

from research_agent.agent.state import PRESETS as V1_PRESETS
from research_agent.agent.state import SETTINGS as V1

SETTINGS = {
    "max_seconds": {**V1["max_seconds"],
                    "description": "変えなければ、調べる対象の数に合わせて自動で延ばす（最長 1 時間）。答え待ちは含まず、報告の 5 分を含む"},
    "max_pages": {**V1["max_pages"], "maximum": 60,
                  "description": "変えなければ、調べる対象の数に合わせて自動で増やす。渡した資料は数えない"},
    "images": V1["images"],
    "max_tasks": {"type": "integer", "title": "対象の数の上限", "default": 6, "minimum": 1, "maximum": 10,
                  "description": "1 つの依頼で調べる対象の数。探して見つけた対象も含む"},
    "max_leaves": {"type": "integer", "title": "問いの数の上限", "default": 60, "minimum": 10, "maximum": 120,
                   "description": "対象ごとの観点を合わせた数。超えたら、大事でない観点から外す"},
    "file_units": {"type": "integer", "title": "読む資料の量", "default": 30, "minimum": 5, "maximum": 100,
                   "description": "渡した資料のうち読む数（PDF ならページ数）。多いときは関係の深いところから読む"},
    "replan": {"type": "boolean", "title": "途中で問いを足す", "default": True,
               "description": "読んで分かったことから新しく調べるべき問いが出たら、問いと手順を足して調べる（1 回の依頼で 3 つまで）"},
    "confirm_plan": {"type": "boolean", "title": "計画を確かめてから始める", "default": False,
                     "description": "行動計画を立てたところで止まり、作業や観点を直せる"},
}
_EXTRA = {"quick": {"max_tasks": 3, "max_leaves": 30, "file_units": 10},
          "thorough": {"max_tasks": 8, "max_leaves": 100, "file_units": 60}}
PRESETS = {k: {**p, "values": {**p["values"], **_EXTRA.get(k, {})}} for k, p in V1_PRESETS.items()}


def value(state: dict, name: str):
    """依頼の設定の値（なければ既定）。範囲の外の値は範囲に収める。"""
    spec = SETTINGS[name]
    v = (state.get("settings") or {}).get(name, spec["default"])
    if spec["type"] == "boolean":
        return bool(v)
    try:
        v = int(v)
    except (TypeError, ValueError):
        return spec["default"]
    return min(spec["maximum"], max(spec["minimum"], v))

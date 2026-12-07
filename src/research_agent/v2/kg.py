"""知識グラフ（事実の記憶。仕様書 3.4）。1 回の調査の中では状態の辞書で持つ（チェックポイントにそのまま載る）。

    kg = {"entities": {id: Entity}, "claims": {id: Claim}, "sources": {url: Source}}

- 実体: 調べた対象（S1 は 1 つ。Wikidata の ID があれば付ける）と、ページに出てきた別の対象（控え）
- 主張: 主語・述語（観点）・値（S1 は事実の文。数量が読めれば数も持つ）・根拠（引用と資料）。
  同じ主語・述語・値の主張は 1 つにまとめ、根拠を束ねる（独立した出典の数が正しく数えられる）
- 状態（確認済み・出典不足・未発見）は、V1.0 の網羅表の判定（coverage.status_of）で付ける。資料（Tier 0）は渡さない（仕様書 6.7）
- 食い違い: 同じ主語・述語で、数量が 5% より大きく違い、別のサイトの主張どうし（プログラムで見つける）
"""

from __future__ import annotations

import unicodedata
from urllib.parse import urlparse

from research_agent.v2.values import quantity

FOCUS = "focus"
CONFLICT_RATIO = 0.05
LEVEL = {"確認済み": "ok", "出典不足": "weak", "未発見": "miss"}


def empty() -> dict:
    return {"entities": {}, "claims": {}, "sources": {}}


def _key(s: str) -> str:
    return unicodedata.normalize("NFKC", s or "").replace(" ", "").replace("　", "").lower()


def _site(url: str) -> str:
    return (urlparse(url).hostname or "").removeprefix("www.")


def set_focus(kg: dict, label: str, qid: str = "", description: str = "", type_: str = "") -> None:
    e = kg["entities"].setdefault(FOCUS, {"id": FOCUS, "label": label, "stub": False})
    e.update({k: v for k, v in {"label": label, "qid": qid, "description": description, "type": type_}.items() if v})


def add_stub(kg: dict, label: str, relation: str) -> None:
    eid = "other:" + label
    kg["entities"].setdefault(eid, {"id": eid, "label": label, "stub": True, "relation": relation, "of": FOCUS})


def add_source(kg: dict, url: str, title: str = "", tier: int | None = None) -> None:
    s = kg["sources"].setdefault(url, {"url": url})
    if title:
        s["title"] = title
    if tier is not None:
        s["tier"] = tier


def add_claim(kg: dict, subject: str, predicate: str, text: str, quote: str, source: str) -> tuple[dict, bool]:
    """主張を足す（同じ主語・述語・値なら根拠を束ねる）。(主張, 新しく作ったか) を返す。"""
    for c in kg["claims"].values():
        if c["subject"] == subject and c["predicate"] == predicate and _key(c["value"]) == _key(text):
            if not any(e["source"] == source and e["quote"] == quote for e in c["evidence"]):
                c["evidence"].append({"source": source, "quote": quote})
            return c, False
    cid = f"c{len(kg['claims']) + 1}"
    q = quantity(text)
    c = {"id": cid, "subject": subject, "predicate": predicate, "value": text,
         "quantity": list(q) if q else None, "evidence": [{"source": source, "quote": quote}], "conflicts": []}
    kg["claims"][cid] = c
    return c, True


def claims_of(kg: dict, subject: str, predicate: str) -> list[dict]:
    return [c for c in kg["claims"].values() if c["subject"] == subject and c["predicate"] == predicate]


def find_conflicts(kg: dict) -> list[tuple[str, str]]:
    """同じ主語・述語で数量が食い違う主張の組（別のサイトどうし）。見つけた組は主張の conflicts にも入れる。"""
    found = []
    claims = list(kg["claims"].values())
    for i, a in enumerate(claims):
        for b in claims[i + 1:]:
            if a["subject"] != b["subject"] or a["predicate"] != b["predicate"] or not a["quantity"] or not b["quantity"]:
                continue
            (va, ua), (vb, ub) = a["quantity"], b["quantity"]
            if ua != ub or max(abs(va), abs(vb)) == 0 or abs(va - vb) / max(abs(va), abs(vb)) <= CONFLICT_RATIO:
                continue
            if not ({_site(e["source"]) for e in a["evidence"]} ^ {_site(e["source"]) for e in b["evidence"]}):
                continue
            found.append((a["id"], b["id"]))
            for x, y in ((a, b), (b, a)):
                if y["id"] not in x["conflicts"]:
                    x["conflicts"].append(y["id"])
    return found


def update_event(kg: dict, coverage: list[dict]) -> dict:
    """画面へ送る kg.update（7.1。S1 は小さいので全体を送る）。述語の状態は網羅表の行から付ける。"""
    status = {r["aspect"]: r["status"] for r in coverage}
    return {
        "entities": [{"id": e["id"], "label": e["label"], "type": e.get("type", ""), "qid": e.get("qid", ""),
                      "stub": e.get("stub", False)} for e in kg["entities"].values()],
        "sources": [{"url": s["url"], "title": s.get("title", ""), "tier": s.get("tier")} for s in kg["sources"].values()],
        "claims": [{"id": c["id"], "subject": c["subject"], "predicate": c["predicate"], "value": c["value"],
                    "status": status.get(c["predicate"], ""), "level": LEVEL.get(status.get(c["predicate"], ""), ""),
                    "evidence": c["evidence"], "conflicts": c["conflicts"]} for c in kg["claims"].values()],
    }

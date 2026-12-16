"""計画を確かめてから始める（設定 confirm_plan。仕様書 3.5 の 6）。質問の文と、答えの読み取り（どちらもプログラム）。

答え方:  1 = この計画で始める ／ 2 = 作業を減らす（「2: 1,3」か、2 の後で番号）／ 3 = 観点を足す・外す（「足す 受賞歴、外す 愛称」）／ 4 = やめる
読み取れない答えは、もう一度聞く。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from research_agent.v2 import qtree

TASKS, ASPECTS = "tasks", "aspects"
MAX_ADDED = 5


@dataclass
class Result:
    state: str                                  # go / stop / changed / ask（もう一度聞く）
    mode: str = ""                              # 次に聞くこと（TASKS / ASPECTS。空なら初めの質問）
    task_order: list[str] = field(default_factory=list)
    aspects: dict[str, list[dict]] = field(default_factory=dict)
    extra: list[str] = field(default_factory=list)


def _can_drop_tasks(s: dict) -> bool:
    return s.get("shape") in ("list", "compare") and len(s["task_order"]) >= 2


def _can_edit_aspects(s: dict) -> bool:
    return s.get("shape") in ("single", "list", "compare")


def _names(s: dict) -> list[str]:
    return [(s["tasks"][t].get("target") or {}).get("label") or s["labels"].get(t) or s["request"] for t in s["task_order"]]


def _aspect_names(s: dict) -> list[str]:
    return list(dict.fromkeys(a["name"] for t in s["task_order"] for a in s["tasks"][t].get("aspects", [])))


def question(s: dict, mode: str = "") -> str:
    if mode == TASKS:
        rows = "\n".join(f"・{i}番 {n}" for i, n in enumerate(_names(s), 1))
        return f"どの作業を外しますか？ 番号で書いてください（例: 1,3）。\n{rows}"
    if mode == ASPECTS:
        return (f"今の観点: {'・'.join(_aspect_names(s))}\n"
                "足す観点・外す観点を書いてください（例: 足す 受賞歴、外す 愛称）。")
    lines = ["この計画で調べます。"]
    if s.get("stages"):
        lines += [f"・{i}段目: {st['subject']} の {st['predicate']}" for i, st in enumerate(s["stages"], 1)]
    elif s.get("listing"):
        c = "・".join(f"{x['predicate']} {x['condition']}" for x in s["listing"]["criteria"])
        lines.append(f"・{s['listing']['type']}を {s['listing']['want']} 件探す" + (f"（{c}）" if c else ""))
        if s.get("compare"):
            lines.append(f"・見つけた対象ごとに調べる: {'・'.join(s['compare'])}")
    else:
        lines += [f"・{n}: {'・'.join(a['name'] for a in s['tasks'][t].get('aspects', []))}" for n, t in zip(_names(s), s["task_order"])]
    limit = int((s.get("settings") or {}).get("max_seconds") or 900)
    lines.append(f"時間: 長くて {round(limit / 60)} 分")
    lines.append("1. この計画で始める")
    if _can_drop_tasks(s):
        lines.append("2. 作業を減らす")
    if _can_edit_aspects(s):
        lines.append("3. 観点を足す・外す")
    lines.append("4. やめる")
    return "\n".join(lines)


def _numbers(text: str, limit: int) -> list[int]:
    return [n for n in dict.fromkeys(int(x) for x in re.findall(r"\d+", text)) if 1 <= n <= limit]


def _drop_tasks(s: dict, text: str) -> Result:
    drop = _numbers(text, len(s["task_order"]))
    if not drop or len(drop) == len(s["task_order"]):
        return Result("ask", TASKS)
    return Result("changed", task_order=[t for i, t in enumerate(s["task_order"], 1) if i not in drop], extra=list(s.get("extra_aspects", [])))


def _edit_aspects(s: dict, text: str) -> Result:
    """「足す A・B、外す C」。動詞は前でも後でもよい（「A を足して」）。"""
    add, drop = [], []
    current = {qtree.key(a): a for a in _aspect_names(s)}
    verb = ""
    for part in re.split(r"[、,。\n/／]+", text):
        here = "add" if re.search(r"足|追加|加え|増や", part) else "drop" if re.search(r"外|除|消|減ら|要らな|いらな|不要", part) else ""
        verb = here or verb
        body = re.sub(r"(観点|を)?\s*(足(す|して)|追加(する|して)?|加え(る|て)|増や(す|して)|外(す|して)|除(く|いて)|消(す|して)|減ら(す|して)"
                      r"|要らない|いらない|不要)(ください|下さい)?[:：]?", " ", part)
        names = [n.strip(" 　「」:：はを") for n in re.split(r"[・ 　]+", body)]
        for n in (n for n in names if n and len(n) <= 20):
            if verb == "drop" and qtree.key(n) in current:
                drop.append(current[qtree.key(n)])
            elif verb == "add" and qtree.key(n) not in current:
                add.append(n)
    add, drop = list(dict.fromkeys(add))[:MAX_ADDED], list(dict.fromkeys(drop))
    if (not add and not drop) or (not add and len(drop) >= len(current)):
        return Result("ask", ASPECTS)
    aspects = {t: [a for a in s["tasks"][t].get("aspects", []) if a["name"] not in drop] + [{"name": n, "words": n} for n in add]
               for t in s["task_order"]}
    return Result("changed", task_order=list(s["task_order"]), aspects=aspects, extra=[*s.get("extra_aspects", []), *add])


def apply(s: dict, mode: str, answer: str) -> Result:
    text = unicodedata.normalize("NFKC", answer).strip()
    if re.fullmatch(r"(やめ(る|て|ます)|中止|キャンセル).*", text):
        return Result("stop")
    if mode == TASKS:
        return _drop_tasks(s, text)
    if mode == ASPECTS:
        return _edit_aspects(s, text)
    if re.match(r"1(\D|$)", text) or re.match(r"(はい|ok|お願い|始め|これで)", text, re.I):
        return Result("go")
    if re.match(r"4(\D|$)", text):
        return Result("stop")
    if re.match(r"2(\D|$)", text) and _can_drop_tasks(s):
        return _drop_tasks(s, text[1:]) if re.search(r"\d", text[1:]) else Result("ask", TASKS)
    if re.match(r"3(\D|$)", text) and _can_edit_aspects(s):
        return _edit_aspects(s, text[1:]) if text[1:].strip(" .:番") else Result("ask", ASPECTS)
    if _can_edit_aspects(s) and re.search(r"足|追加|外|除", text):
        return _edit_aspects(s, text)
    return Result("ask")

"""複数の対象・段・列挙の報告（仕様書 5.10）。単一の対象の報告は V1.0 の respond をそのまま使う（graph.py）。

1. 出典の表を依頼全体で 1 つ作る（どの節でも同じ番号）。並びは、各対象の概要 → 確かめた事実の順（V1.0 の collect_sources と同じ決め方）
2. 比較表をプログラムで作る（行 = 対象、列 = 比べる観点。マス = 問いの木の葉の答えのうち Tier の高いものと出典番号）
3. 対象ごとの節を V1.0 の書き方（RESPOND_SYSTEM）で書く。材料はその対象の事実だけ、出典番号は 1 の表のもの
4. 結論を書く（SYNTHESIZE_SYSTEM）。材料は比較表と各節の要点
5. 段をたどる依頼は、比較表の代わりに「たどった段」を並べる。列挙は、条件を確かめられなかった候補を本文に入れず、別の節に並べる
6. V1.0 の assemble で、食い違い・確かめきれなかったこと・画像・出典の節を付ける（どれも対象の名前を頭に付けてまとめた状態から）
"""

from __future__ import annotations

import re

from research_agent.agent import prompts as v1p
from research_agent.agent import telemetry as v1t
from research_agent.agent.report import (SourceTable, assemble, cited_db_records, drop_sentences_with,
                                         strip_program_sections, unsupported_names)
from research_agent.tiers import canonical, page_tier
from research_agent.v2 import files as v2files
from research_agent.v2 import prompts, qtree

CELL_CHARS = 60
MAX_CITES = 3
UNION_KEYS = ("pages", "page_tiers", "reprints", "db_records")


def report_tasks(s: dict) -> list[str]:
    """報告に書く作業。一覧を探す作業そのものは書かない（見つけた対象を書く）。"""
    return [t for t in s["task_order"] if t in s["tasks"] and s["specs"][t]["kind"] != "list"]


def file_only_note(s: dict, coverage: list[dict]) -> str:
    """渡された資料にだけ書かれている観点の申告（資料だけで答える依頼では、前提に書いてあるので要らない）。"""
    names = [r["aspect"] for r in coverage if r["status"] == qtree.FILE_ONLY and not r.get("file_only_ok")]
    return f"{'・'.join(names)}: 渡された資料にだけ書かれていて、公開の情報では確かめられていません" if names else ""


def combined(s: dict) -> dict:
    """作業ごとの V1.0 の状態を 1 つにまとめた状態（報告の部品・結果の成果物が読む）。観点の名前には対象の名前を頭に付ける。"""
    out: dict = {"request": s["request"], "feasibility": s.get("feasibility"), "assumptions": list(s.get("assumptions", [])),
                 "settings": s.get("settings", {}), "trace": s.get("trace", []), "verified": [], "coverage": [], "conflicts": [],
                 "images": [], "image_log": [], "failures": list(s.get("failures", [])), "aspects": []}
    for k in UNION_KEYS:
        out[k] = {}
    for tid in report_tasks(s):
        ts, label = s["tasks"][tid], s["labels"][tid]
        for k in UNION_KEYS:
            out[k].update(ts.get(k, {}))
        out["verified"] += [{**f, "task": tid} for f in ts.get("verified", [])]
        out["coverage"] += [{**r, "aspect": f"{label}・{r['aspect']}", "task_id": tid} for r in ts.get("coverage", [])]
        found = v2files.with_disagreements(ts.get("conflicts", []), [q for q in qtree.leaves(s["qtree"]) if q.get("task") == tid])
        out["conflicts"] += [{**c, "aspect": f"{label}・{c['aspect']}"} for c in found]
        out["images"] += [{**im, "task": tid} for im in ts.get("images", [])]
        out["image_log"] += ts.get("image_log", [])
        out["failures"] += [f for f in ts.get("failures", []) if f not in out["failures"]]
        out["assumptions"] += [a for a in ts.get("assumptions", []) if a not in out["assumptions"]]
        if ts.get("images_checked"):
            out["images_checked"] = True
    for tid in s["task_order"]:                    # 一覧を探す作業の失敗（検索エンジンの不調など）も申告する
        if tid in s["tasks"] and tid not in report_tasks(s):
            out["failures"] += [f for f in s["tasks"][tid].get("failures", []) if f not in out["failures"]]
    if note := file_only_note(s, out["coverage"]):
        out["stop_note"] = note
    return out


def source_list(s: dict, view: dict) -> list[dict]:
    """出典の並び: 各対象の概要（Wikipedia の冒頭など）→ 確かめた事実（V1.0 の collect_sources と同じ決め方を、対象の数だけ）。"""
    urls = [s["tasks"][t]["summary_url"] for t in report_tasks(s)
            if s["tasks"][t].get("target_summary") and s["tasks"][t].get("summary_url")]
    urls += [f["source"] for f in view["verified"]]
    by_key: dict[str, str] = {}
    for u in urls:
        by_key.setdefault(canonical(u), u)
    return [{"title": view["pages"].get(u, u), "url": u, "tier": page_tier(u, view)} for u in by_key.values()]


def columns(s: dict) -> list[str]:
    """比較表の列: 列挙の条件と、依頼にある比べる観点。なければ、すべての対象に共通する観点（最大 5）。段をたどる依頼では作らない。"""
    if s.get("stages"):
        return []
    named = [c["predicate"] for c in (s.get("listing") or {}).get("criteria", [])] + list(s.get("compare", []))
    if named:
        return list(dict.fromkeys([*named, *s.get("extra_aspects", [])]))
    sets = [[a["name"] for a in s["tasks"][t].get("aspects", [])] for t in report_tasks(s)]
    common = [a for a in (sets[0] if sets else []) if all(a in x for x in sets[1:])]
    return common[:5]


def comparison(s: dict, table: SourceTable) -> tuple[str, dict]:
    """比較表（Markdown）と、画面へ送る compare.table の中身。"""
    cols = columns(s)
    if not cols or not report_tasks(s):
        return "", {}
    head = "| 対象 | " + " | ".join(cols) + " |\n|" + "---|" * (len(cols) + 1)
    lines, rows = [head], []
    for tid in report_tasks(s):
        cells, md = [], []
        for col in cols:
            answers = qtree.ranked_answers(qtree.leaf(s["qtree"], tid, col) or {})
            if not answers:
                cells.append({"text": "見つからなかった", "source_ids": [], "status": "未発見"})
                md.append("見つからなかった")
                continue
            c = answers[0]
            nums = sorted({table.number[e["source"]] for e in c["evidence"] if e["source"] in table.number})[:MAX_CITES]
            value = cell_value(c["value"])
            text = value if len(value) <= CELL_CHARS else value[:CELL_CHARS] + "…"
            note = "（出典で異なる）" if c["conflicts"] else "（資料）" if all(e["tier"] == 0 for e in c["evidence"]) else ""
            md.append(text.replace("|", "／") + "".join(f" [{n}]" for n in nums) + note)
            cells.append({"text": text, "source_ids": [f"s{n}" for n in nums], "status": "食い違い" if c["conflicts"] else "あり"})
        lines.append(f"| {s['labels'][tid].replace('|', '／')} | " + " | ".join(md) + " |")
        rows.append({"task_id": tid, "entity": s["labels"][tid], "cells": cells})
    return "\n".join(lines), {"columns": cols, "rows": rows}


_ENDING = re.compile(r"(?:である|です|だ|とされる|とされている|となっている|であった)?[。.]?$")
_TOPIC = re.compile(r"^([^0-9０-９、。]{1,15}?)は(.+)$")


def cell_value(text: str) -> str:
    """比較表のマスに入れる値: 事実の文から、主語（「北岳の標高は」）と文の終わり（「である」）を除いたもの。
    「北岳の標高は3,193メートルである」→「3,193メートル」。主語の形でない文は、終わりだけを除く。"""
    t = _ENDING.sub("", text.strip()).strip()
    if (m := _TOPIC.match(t)) and len(m.group(2).strip()) >= 2:
        t = m.group(2).strip()
    return t or text


def _checked(llm, system: str, materials: str) -> str:
    """V1.0 と同じ確かめ: 材料にない名前を書いたら 1 回だけ書き直させ、それでも残る文は除く。"""
    body = strip_program_sections(llm.chat_text(system, materials))
    if bad := unsupported_names(body, materials):
        retry = materials + ("\n\n注意: 前の回答に、材料にない名前・表記（" + "、".join(bad)
                             + "）がありました。材料にある表記だけを使って書き直してください。")
        body = strip_program_sections(llm.chat_text(system, retry))
        if bad := unsupported_names(body, materials):
            body = drop_sentences_with(body, bad)
    return body.strip()


def _demote(body: str) -> str:
    """節の中の小見出し（### 観点）を一段下げる（対象の見出しの下に入れるため）。"""
    return re.sub(r"^(#{1,3}) ", lambda m: "#" * (len(m.group(1)) + 1) + " ", body, flags=re.M)


def final_value(s: dict, llm) -> str:
    """段をたどる依頼の、最後の段の答えの名前。前の段と同じく、確かめた事実から名前を取り出させ、事実か引用にあるものだけを使う。
    前は最後の段だけ、いちばん確かな事実の文をそのまま答えにしていたので、「現在の総長」に「2020年まで総長を務めた」人の文を
    答えとして並べていた（2026-12-19）。取り出せなければ空（分からなかった）。"""
    stages = s.get("stages") or []
    if not stages or s["bindings"].get(stages[-1]["var"]) or stages[-1]["tid"] not in s.get("tasks", {}):
        return ""
    leaf = next((q for q in qtree.leaves(s["qtree"]) if q.get("task") == stages[-1]["tid"]), None)
    answers = qtree.ranked_answers(leaf or {})[:8]
    if not answers:
        return ""
    try:
        out = llm.chat_json(prompts.BIND_SYSTEM, prompts.bind_user(leaf["text"], answers), prompts.BIND_SCHEMA)
    except Exception:  # noqa: BLE001 - 取り出せなければ「分からなかった」と書く
        return ""
    value = str(out.get("value", "")).strip().strip("「」")
    body = qtree.key(" ".join(t for a in answers for t in (a["value"], *(e["quote"] for e in a["evidence"]))))
    return value if 0 < len(value) <= 60 and qtree.key(value) in body else ""


def chain_lines(s: dict, final: str = "") -> list[str]:
    """たどった段: 「iPS細胞 の 発見者 → 山中伸弥」。最後の段は final（事実から取り出した名前）。"""
    out = []
    stages = s.get("stages") or []
    for i, st in enumerate(stages, 1):
        subject = s["labels"].get(st["tid"], st["subject"])
        answer = s["bindings"].get(st["var"]) or (final if i == len(stages) else "")
        leaf = next((q for q in qtree.leaves(s["qtree"]) if q.get("task") == st["tid"]), {})
        # 出典が足りない答え（個人のサイト 1 つだけなど）は、そう分かるように書く（結論でも言い切らせない）
        weak = "（出典が十分でなく、確かめきれていない）" if answer and leaf.get("status") != qtree.ANSWERED else ""
        out.append(f"{i}. {subject} の {st['predicate']} → {answer or '分からなかった'}{weak}")
    return out


def excluded_section(s: dict) -> str:
    """条件に合わなかった・確かめられなかった候補（本文には書いていないことが分かるように、理由と並べる）。"""
    lines = [f"- {s['labels'][t]}: {why}" for t, why in (s.get("excluded") or {}).items()]
    listing = s.get("listing") or {}
    found = len(report_tasks(s))
    if listing and found < listing["asked"]:
        lines.append(f"- 依頼の {listing['asked']} 件のうち、条件に合うと確かめられたのは {found} 件でした")
    return "\n### 条件に合うと確かめられなかった候補\n" + "\n".join(lines) if lines else ""


def synthesize(s: dict, llm) -> tuple[str, dict, SourceTable, dict]:
    """複数の対象の報告。(報告, まとめた状態, 出典の表, 比較表) を返す。"""
    view = combined(s)
    table = SourceTable(source_list(s, view))
    table_md, table_ev = comparison(s, table)
    if table_ev:
        v1t.emitter()("compare.table", **table_ev)
    sections: dict[str, str] = {}
    for tid in report_tasks(s):
        ts = s["tasks"][tid]
        materials = v1p.respond_user({**ts, "verified": v2files.marked(ts.get("verified", []))}, table.sources)
        sections[s["labels"][tid]] = _checked(llm, v1p.RESPOND_SYSTEM, materials) if ts.get("verified") else \
            "確かめられた事実は見つかりませんでした。"
    conflicts = [f"{c['aspect']}・{c['topic']}" for c in view["conflicts"]]
    chain = chain_lines(s, final_value(s, llm)) if s.get("stages") else []
    conclusion = _checked(llm, prompts.SYNTHESIZE_SYSTEM, prompts.synthesize_user(s["request"], table_md, sections, conflicts, chain)) \
        if sections else "条件に合う対象は見つかりませんでした。"
    parts = [f"## {s.get('title') or s['request']}"]
    if view["assumptions"]:
        parts.append("\n".join(view["assumptions"]))
    parts.append("### 結論\n" + conclusion)
    if chain:
        parts.append("### たどった段\n" + "\n".join(chain) + (f"\n\n{s['chain_stop']}" if s.get("chain_stop") else ""))
    if table_md:
        parts.append("### 比較表\n" + table_md)
    parts += [f"### {label}\n" + _demote(body) for label, body in sections.items()]
    if left := excluded_section(s):
        parts.append(left.strip())
    answer = assemble({**view, "aspects": []}, "\n\n".join(parts), table)
    v1t.emitter()("report", answer=answer, sources=[{**e, "host": v1t.host(e["url"])} for e in table.entries()],
                  db_cited=cited_db_records(view, table))
    return answer, view, table, table_ev

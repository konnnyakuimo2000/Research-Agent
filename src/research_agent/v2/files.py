"""渡されたファイルを調べる材料にする（仕様書 6.5〜6.7）。

ファイルの単位（PDF のページ・表の行の範囲など）は、V1.0 の「分野別データベースの記録」と同じ形（`db_records`）で作業の状態に入れる。
V1.0 の読み取りは、記録があればページを取りに行かずにその文を本文として読むので、V1.0 のファイルを変えずに、ページと同じ
取り出しと引用の照合が使える。出典の URL は `upload://<file_id>/<ref>`。

Tier は 0（USER_TIER）。V1.0 の網羅表（coverage）は Tier を小さいほど良いと比べるので、資料の事実は外して数え、
資料だけで支えられた観点は「資料のみ」にする（coverage()）。
"""

from __future__ import annotations

from research_agent.agent import coverage as cov
from research_agent.tiers import canonical
from research_agent.tools.files import USER_TIER, FileDoc, is_upload, row_text, safe_sheet, split_upload, upload_url
from research_agent.v2 import qtree

DATABASE = "資料"
TITLE_PREFIX = "資料: "


def records(docs: list[FileDoc]) -> tuple[dict[str, dict], dict[str, str]]:
    """(db_records に足す記録, pages に足す URL → 題)。"""
    recs, titles = {}, {}
    for d in docs:
        for u in d.units:
            url = upload_url(d.file_id, u.ref)
            titles[url] = TITLE_PREFIX + u.title
            recs[canonical(url)] = {"url": url, "title": titles[url], "text": u.text, "database": DATABASE, "source_id": "",
                                    "kind": "", "holder_url": "", "identity": "", "fields": []}
    return recs, titles


def attach(ts: dict, docs: list[FileDoc], urls: list[str]) -> None:
    """選んだ単位（urls）を、読める資料として作業の状態に入れる（全部を入れると、途中の記録が大きくなりすぎる）。"""
    recs, titles = records(docs)
    keep = set(urls)
    recs, titles = {k: r for k, r in recs.items() if r["url"] in keep}, {u: t for u, t in titles.items() if u in keep}
    ts["db_records"] = {**ts.get("db_records", {}), **recs}
    ts["pages"] = {**ts.get("pages", {}), **titles}
    ts["page_tiers"] = {**ts.get("page_tiers", {}), **{k: USER_TIER for k in recs}}


def pick_units(docs: list[FileDoc], words: list[str], limit: int) -> tuple[list[str], int]:
    """読む単位の URL（元の順）と、読まない単位の数。多いときは、問いの言葉が多く出る単位から選ぶ。"""
    units = [(upload_url(d.file_id, u.ref), qtree.key(u.title + u.text)) for d in docs for u in d.units]
    if len(units) <= limit:
        return [u for u, _ in units], 0
    keys = [k for k in dict.fromkeys(qtree.key(w) for w in words) if len(k) >= 2]
    # 言葉の出た回数（1 語は 5 回まで）。同じ点なら先の単位（文書の初めに要点があることが多い）
    score = {url: sum(min(text.count(k), 5) for k in keys) for url, text in units}
    chosen = set(sorted(score, key=lambda u: -score[u])[:limit])
    return [u for u, _ in units if u in chosen], len(units) - limit


def table_targets(docs: list[FileDoc], column: str) -> tuple[FileDoc, list[tuple[int, str]]] | None:
    """対象の一覧として使う表と、(行の番号, 対象の名前)。列の名前は LLM が写したものなので、表にある列だけを認める。"""
    for d in docs:
        if not d.table:
            continue
        names = {qtree.key(c): i for i, c in enumerate(d.table["columns"])}
        i = names.get(qtree.key(column))
        if i is None:
            continue
        seen, out = set(), []
        for n, row in enumerate(d.table["rows"]):
            name = row[i].strip()
            if name and (k := qtree.key(name)) not in seen:
                seen.add(k)
                out.append((n, name))
        if out:
            return d, out
    return None


def row_source(doc: FileDoc, n: int) -> tuple[str, str]:
    """(行を指す URL, 題)。行番号は元のファイルの番号。"""
    t = doc.table or {}
    line = n + t.get("first_row", 2)
    ref = f"{safe_sheet(t['sheet'])}!r{line}" if t.get("sheet") else f"r{line}"
    return upload_url(doc.file_id, ref), f"{TITLE_PREFIX}{doc.name} {line} 行目"


def row_facts(doc: FileDoc, n: int, aspects: list[str]) -> list[dict]:
    """その行の、調べる観点と同じ名前の列の値を、資料の事実にする（引用は行の文）。"""
    t = doc.table or {"columns": [], "rows": []}
    row, url = t["rows"][n], row_source(doc, n)[0]
    by_key = {qtree.key(a): a for a in aspects}
    quote = row_text(t["columns"], row)[:300]
    return [{"text": f"{by_key[qtree.key(c)]}は {v}", "quote": quote, "aspect": by_key[qtree.key(c)], "source": url}
            for c, v in zip(t["columns"], row) if v and qtree.key(c) in by_key]


def coverage(ts: dict) -> list[dict]:
    """網羅表。Web の出典だけで V1.0 の判定をし、資料の事実は別に数える（file_facts）。"""
    facts = ts.get("verified", [])
    web = [f for f in facts if not is_upload(f["source"])]
    rows = cov.build_coverage(ts.get("aspects", []), web, ts)
    if len(web) == len(facts):
        return rows
    for r in rows:
        mine = [f for f in facts if f.get("aspect") == r["aspect"] and is_upload(f["source"])]
        if not mine:
            continue
        r["file_facts"] = len(mine)
        r["facts"] += len(mine)
        r["sources"] = [*r["sources"], *dict.fromkeys(f["source"] for f in mine)]
        if r["status"] == cov.MISSING:
            r["status"] = qtree.FILE_ONLY
    return rows


def with_disagreements(conflicts: list[dict], leaves: list[dict]) -> list[dict]:
    """V1.0 の食い違いの一覧に、資料と公開の出典の数量の食い違い（qtree がプログラムで見つけたもの）を足す。"""
    out = list(conflicts)
    for q in leaves:
        if any(c["aspect"] == q["predicate"] for c in out):
            continue
        by_id = {a["id"]: a for a in q.get("answers", [])}
        for a in by_id.values():
            others = [by_id[i] for i in a["conflicts"] if i in by_id and not qtree.from_file(by_id[i])]
            if qtree.from_file(a) and others:
                facts = [{"text": x["value"], "quote": x["evidence"][0]["quote"], "source": x["evidence"][0]["source"], "aspect": q["predicate"]}
                         for x in (a, *others[:2])]
                out.append({"aspect": q["predicate"], "topic": "渡された資料と公開の情報", "facts": facts})
                break
    return out


def marked(facts: list[dict]) -> list[dict]:
    """報告の材料にする事実。資料が根拠のものは、文の終わりに（資料）を付ける（報告でも資料によると分かるように）。"""
    return [{**f, "text": f"{f['text']}（資料）"} if is_upload(f["source"]) else f for f in facts]


def source_fields(url: str) -> dict:
    """成果物の出典に足す項目（ファイルの出典だけ）。"""
    if not is_upload(url):
        return {}
    file_id, ref = split_upload(url)
    return {"kind": "file", "file_id": file_id, "ref": ref, "tier": USER_TIER}

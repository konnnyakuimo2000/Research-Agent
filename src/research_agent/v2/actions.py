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

`read_v1` は V1.0 の取り出し（EXTRACT_SYSTEM・引用の照合・転載・Tier の調整）をそのまま使う。V2.0 で足した Action:
- `files`: 渡された資料の単位（PDF のページなど）を、V1.0 の「データベースの記録」と同じ道で読む（取りに行かない。v2/files.py）
- `list_search`・`read_list`: 条件に合う対象を探し、ページから候補を抜き出す（列挙。V1.0 の取り出しは対象が 1 つに決まって
  いる前提なので使えない）
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any

from research_agent.agent import telemetry as v1t
from research_agent.agent.nodes import Nodes
from research_agent.agent.quotes import normalize, quote_in_text
from research_agent.agent.state import PAGES_PER_READ
from research_agent.llm import ContextPool
from research_agent.tiers import by_tier, canonical, page_tier
from research_agent.tools import fetch as fetch_tools
from research_agent.tools import databases, searxng, wikimedia
from research_agent.v2 import prompts as v2p
from research_agent.v2 import websearch
from research_agent.v2.nodes import LLM_FAILED
from research_agent.v2.values import missing_values

ActionState = dict[str, Any]   # 作業ごとの V1.0 の状態の切れ端（AgentState の一部）

LIST_WIKI_RESULTS = 3          # 一覧を探す検索に足す、Wikipedia の検索の結果の数
LIST_PAGE_CHARS = 16000        # 一覧のページから候補を抜き出すときに読む長さ（一覧の記事は長く、8000 字では後半の項目が切れる）


def _note_degraded(state: ActionState, unresponsive: list[str]) -> None:
    """検索エンジンの不調を、報告で申告する失敗として記録する（「Web 検索」で始まるので、報告に注意書きが付く）。"""
    if websearch.degraded(unresponsive) and websearch.FAILURE not in state.get("failures", []):
        state["failures"] = [*state.get("failures", []), websearch.FAILURE]

ACTIONS = ("search", "lookup", "official", "fetch", "read_v1", "images", "conflicts", "files", "list_search", "read_list")


# 分野別データベースのサイト（画面のアイコンのため。config/databases.toml の function → ホスト）
DB_HOST = {"orcid": "orcid.org", "cinii": "cir.nii.ac.jp", "ndl_creator": "ndlsearch.ndl.go.jp", "ndl": "ndlsearch.ndl.go.jp",
           "inaturalist": "www.inaturalist.org", "japan_search": "jpsearch.go.jp", "estat_population": "www.e-stat.go.jp",
           "crossref_search": "www.crossref.org", "arxiv": "arxiv.org", "openalex": "openalex.org",
           "yahoo_shopping": "shopping.yahoo.co.jp", "rakuten": "www.rakuten.co.jp"}


def databases_to_ask(subject_type: str, request: str) -> list[dict]:
    """これから引くデータベース（名前とホスト）。選び方は databases.lookup と同じ（結果は、引き終えた後の databases イベント）。"""
    out = []
    for d in databases._config().get("databases", []):
        need = d.get("requires_env") or []
        if (subject_type in d.get("types", []) and d.get("available", True) and d.get("function") in databases.FUNCTIONS
                and all(os.getenv(k) for k in ([need] if isinstance(need, str) else need)) and databases.wanted(d, request)):
            out.append({"name": d["name"], "host": DB_HOST.get(d["function"], "")})
    return out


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
        _note_degraded(state, state.get("unresponsive", []))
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
        ev = v1t.emitter()
        ev("databases.start", databases=databases_to_ask(state["subject_type"], state.get("request", "")))
        res = self._run("lookup", state, lambda s: self.nodes._lookup_databases(s, ev))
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
        # LLM に頼めなかったページは、読んだことにしない（後の読み込みでもう一度読む。v2/nodes.py）
        failed = [p for p in state.get("pages_read", []) if p.get("reason") == LLM_FAILED]
        if failed:
            state["pages_read"] = [p for p in state["pages_read"] if p.get("reason") != LLM_FAILED]
            state["llm_failed_pages"] = state.get("llm_failed_pages", 0) + len(failed)
            res.failures = list(dict.fromkeys([*res.failures, f"{len(failed)} ページは LLM に頼めなかった"]))
            res.ok = False
        res.facts = list(state.get("verified", []))[before:]
        return res

    def images(self, state: ActionState) -> ActionResult:
        """画像の探索と確認（V1.0 の find_images）。"""
        res = self._run("images", state, lambda s: self.nodes.find_images(s))
        res.value = list(res.delta.get("images", []))
        return res

    def conflicts(self, state: ActionState) -> ActionResult:
        """出典どうしの食い違い（V1.0 の check_conflicts。文の値に使う。数量は問いの木がプログラムで見る: 仕様書 3.4）。"""
        res = self._run("conflicts", state, lambda s: self.nodes.check_conflicts(s))
        res.value = list(res.delta.get("conflicts", []))
        return res

    def files(self, state: ActionState, urls: list[str]) -> ActionResult:
        """渡された資料の単位を読む（V1.0 の read_pages を、この単位だけの読む一覧で呼ぶ）。
        Web のページの数の上限には数えない。"""
        before = len(state.get("verified", []))
        web = {k: state.get(k, d) for k, d in (("pages_read", []), ("reading_list", []), ("priority_urls", []), ("stale_reads", 0))}
        only = {**state, "pages_read": [], "reading_list": [], "priority_urls": list(urls), "databases_checked": True}
        res = self._run("files", only, lambda s: self.nodes.read_pages(s))
        checked = state.get("databases_checked", False)
        read = only.get("pages_read", [])
        state.update({**only, **web, "databases_checked": checked})
        state["files_read"] = state.get("files_read", []) + [p["url"] for p in read if p.get("ok")]
        res.facts = list(state.get("verified", []))[before:]
        return res

    def reread(self, state: ActionState, urls: list[str], aspects: list[str]) -> ActionResult:
        """読んだページを、あとから足した観点だけで読み直す（v2/replan.py）。ページの数の上限には数えず、
        その観点の事実だけを足す（ほかの観点の事実は前に読んだときに取ってある）。"""
        before = len(state.get("verified", []))
        keep = {k: state.get(k, d) for k, d in (("pages_read", []), ("reading_list", []), ("priority_urls", []), ("stale_reads", 0),
                                                 ("aspects", []))}
        only = {**state, "pages_read": [], "reading_list": [], "priority_urls": list(urls), "databases_checked": True,
                "aspects": [a for a in state.get("aspects", []) if a["name"] in aspects]}
        res = self._run("reread", only, lambda s: self.nodes.read_pages(s))
        found = [f for f in only.get("verified", [])[before:] if f.get("aspect") in aspects]
        checked = state.get("databases_checked", False)
        state.update({**only, **keep, "databases_checked": checked, "verified": [*only.get("verified", [])[:before], *found]})
        res.facts = found
        return res

    def list_search(self, state: ActionState, query: str) -> ActionResult:
        """一覧の候補を探す検索。対象が決まっていないので、V1.0 の検索（Wikidata で対象を決める）は使わない。"""
        ev = v1t.emitter()
        ev("search.start", query=query, kind="free", aspect="", site="")

        def run(s: ActionState) -> dict:
            web = searxng.web_search(self.nodes.settings.searxng_url, query)
            # 一覧は百科事典の一覧の記事にまとまっていることが多いので、Wikipedia の検索の結果も必ず候補にする
            # （検索エンジンが不調なら、websearch.guard がもう足している）
            have = {canonical(w.url) for w in web.results}
            web.results += [w for w in websearch.wiki_results(query)[:LIST_WIKI_RESULTS] if canonical(w.url) not in have]
            urls = [w.url for w in web.results if not fetch_tools.is_unreadable(w.url)]
            known = {canonical(u) for u in [*s.get("list_urls", []), *s.get("list_read", [])]}
            new = [u for u in by_tier(urls) if canonical(u) not in known]
            ev("search.done", results=[{"title": w.title, "url": w.url, "host": v1t.host(w.url), "tier": page_tier(w.url, s),
                                        "relevant": True} for w in web.results],
               unresponsive=web.unresponsive, official=[], variants=[], target=None, candidates=[])
            return {"pages": {**s.get("pages", {}), **{w.url: w.title for w in web.results}},
                    "list_urls": by_tier([*s.get("list_urls", []), *new]), "searched": [*s.get("searched", []), query],
                    "unresponsive": sorted({*s.get("unresponsive", []), *web.unresponsive})}

        res = self._run("list_search", state, run)
        _note_degraded(state, state.get("unresponsive", []))
        if not res.ok:
            ev("search.done", results=[], unresponsive=[], official=[], variants=[], target=None, candidates=[],
               failed="検索に失敗した")
            state["failures"] = list(dict.fromkeys([*state.get("failures", []), "Web 検索（SearXNG）に接続できなかった"]))
        res.pages = dict(res.delta.get("pages", {}))
        res.reading = list(state.get("list_urls", []))
        return res

    def read_list(self, state: ActionState, request: str, spec: dict) -> ActionResult:
        """見つけたページ（最大 4 件）から、条件に合う対象の候補を抜き出し、引用を本文と照合する。value は新しい候補の名前。"""
        ev = v1t.emitter()
        urls = list(state.get("list_urls", []))[:PAGES_PER_READ]
        predicates = {c["predicate"] for c in spec.get("criteria", [])}
        for u in urls:
            ev("page.planned", **v1t.page_info(u, state), db="")

        def read(url: str) -> tuple[str, str, list[dict], str]:
            record = state.get("db_records", {}).get(canonical(url))
            ev("page.start", **v1t.page_info(url, state), db=record["database"] if record else "")
            page = (fetch_tools.Page(url, title=record["title"], text=record["text"], ok=True) if record
                    else fetch_tools.fetch_page(url))
            ev("page.fetched", url=url, final_url=page.source_url, ok=page.ok, reason=page.reason, title=page.title,
               chars=len(page.text or ""), images=0)
            if not page.ok:
                return url, page.title, [], page.reason
            text, source = page.text[:LIST_PAGE_CHARS], page.source_url
            ev("page.llm", url=url)
            tier = page_tier(source, state)
            try:
                out = self.nodes._llm("extract", state).chat_json(
                    v2p.LIST_SYSTEM, v2p.list_user(request, spec, [i["name"] for i in state.get("items", [])], page.title, text),
                    v2p.LIST_SCHEMA)
            except Exception as e:  # noqa: BLE001 - このページだけの失敗にする
                ev("page.done", url=url, title=page.title, base_tier=tier, tier=tier, tier_reason="", other_entity="",
                   facts=[], dropped=[], features=[], new_terms=[], error=f"{type(e).__name__}")
                return source, page.title, [], type(e).__name__
            items, dropped = [], []
            for i in out.get("items", []):
                name, quote = str(i.get("name", "")).strip(), str(i.get("quote", ""))
                if not name or len(name) > 60 or not quote_in_text(quote, text) or normalize(name) not in normalize(quote):
                    dropped.append({"text": name, "quote": quote, "why": "引用が本文にない、または引用に名前がない"})
                    continue
                conditions = [{"predicate": c["predicate"], "text": c["text"], "quote": c["quote"], "source": source}
                              for c in i.get("conditions", []) if c.get("predicate") in predicates
                              and quote_in_text(c.get("quote", ""), text) and not missing_values(c.get("text", ""), c["quote"], [name])]
                items.append({"name": name, "evidence": [{"source": source, "quote": quote}], "conditions": conditions})
            ev("page.done", url=url, final_url=source, title=page.title, base_tier=tier, tier=tier, tier_reason="", other_entity="",
               facts=[{"text": i["name"], "aspect": "該当する対象", "quote": i["evidence"][0]["quote"]} for i in items],
               dropped=dropped, features=[], new_terms=[])
            return source, page.title, items, ""

        def run(s: ActionState) -> dict:
            with ContextPool(max_workers=2) as pool:
                results = list(pool.map(read, urls))
            items = [dict(i) for i in s.get("items", [])]
            by_name = {normalize(i["name"]).lower(): i for i in items}
            pages, fresh, reads = dict(s.get("pages", {})), [], []
            for url, (source, title, found, error) in zip(urls, results):
                reads.append({"url": url, "final_url": source, "ok": not error, "reason": error, "extracted": len(found), "verified": len(found)})
                if title:
                    pages.setdefault(source, title)
                for i in found:
                    have = by_name.get(k := normalize(i["name"]).lower())
                    if have is None:
                        by_name[k] = i
                        items.append(i)
                        fresh.append(i["name"])
                    else:
                        have["evidence"] = have["evidence"] + [e for e in i["evidence"] if e not in have["evidence"]]
                        have["conditions"] = have["conditions"] + [c for c in i["conditions"] if c not in have["conditions"]]
            return {"items": items, "new_items": fresh, "pages": pages, "pages_read": [*s.get("pages_read", []), *reads],
                    "list_urls": list(s.get("list_urls", []))[len(urls):], "list_read": [*s.get("list_read", []), *urls],
                    "list_stale": 0 if fresh else s.get("list_stale", 0) + 1}

        res = self._run("read_list", state, run)
        if not res.ok:
            state["list_urls"] = list(state.get("list_urls", []))[len(urls):]       # 同じページで失敗し続けないように
        res.value = list(res.delta.get("new_items", []))
        return res

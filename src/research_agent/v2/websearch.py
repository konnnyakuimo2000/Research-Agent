"""Web 検索の結果を確かめて直す（V2.0。tools/searxng.py の RESULT_GUARD に入れる）。

2026-12-19 の本物の環境で、SearXNG の後ろの検索エンジンがほとんど使えなくなっていた: Brave・Google は回数制限、DuckDuckGo は
時間切れ、Wikidata は拒否、残った Bing は検索語と関係のない結果（「奥穂高岳 標高」→ YouTube、「京都大学 総長」→ Google 翻訳）を
返した。エージェントはそれを普通の結果として読み、「日本の世界自然遺産」の一覧を富士山のページから探して 0 件で終えていた。

- 題名と抜粋に検索の言葉がほとんど出てこない結果は捨てる（関係のないページを読む時間と枠を使わない）
- 結果の多くが関係なかった・結果がなかったときは、検索エンジンの不調として印を付け（報告で申告する）、Wikipedia の
  全文検索で補う
- 日本語・英語以外の Wikipedia（中国語版・古典中国語版など）は読まない（日本語の依頼の出典にしない）
"""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlparse

from research_agent.tools import searxng, wikimedia

DEGRADED = "検索エンジンの不調（検索語と関係のない結果）"
NO_RESULTS = "検索エンジンの不調（結果がない）"
MARKS = (DEGRADED, NO_RESULTS)
FAILURE = "Web 検索のエンジンが不調だった（検索語と関係のない結果ばかり、または結果がなかった）。Wikipedia の検索で補った"
MIN_SCORE = 0.4            # 検索の言葉のかけら（2 文字ずつ）のうち、題名と抜粋に出てくる割合がこれ未満の結果は捨てる
DEGRADED_SHARE = 1 / 3     # 関係のある結果がこの割合未満なら、検索エンジンの不調とみなす
WIKI_RESULTS = 5
TITLE_SCORE = 0.3          # Wikipedia の検索の結果のうち、記事の題に名前のかけらがこの割合以上出てくるものだけを使う

_SITE = re.compile(r"\bsite:\S+")
_SPLIT = re.compile(r"[\s（）()「」『』【】・、。,:：/|]+")
_HIRAGANA = re.compile(r"[ぁ-ゟ]")
_ASCII = re.compile(r"^[a-z0-9.\-_+#]+$")
_WIKI = re.compile(r"^(?:([a-z][a-z-]*)\.)?(?:m\.)?wikipedia\.org$")


def _norm(text: str) -> str:
    return unicodedata.normalize("NFKC", text).lower()


def terms(query: str) -> list[str]:
    """検索の言葉（site: を除き、記号で区切る）。"""
    return [t for t in _SPLIT.split(_norm(_SITE.sub(" ", query))) if t]


def grams(query: str) -> list[str]:
    """関係の判定に使うかけら: 英数字の語はそのまま、それ以外は 2 文字ずつ（ひらがなを含むかけら「につ」「本の」は使わない）。"""
    out: list[str] = []
    for t in terms(query):
        if _ASCII.match(t):
            if len(t) >= 2:
                out.append(t)
            continue
        if len(t) == 1:
            continue
        if len(t) >= 3 and all(_HIRAGANA.match(ch) for ch in t):
            out.append(t)                                  # ひらがなだけの名前（「あかつき」）は、語のまま見る
            continue
        out += [g for g in (t[i:i + 2] for i in range(len(t) - 1)) if not _HIRAGANA.search(g)]
    return list(dict.fromkeys(out))


def score(query: str, text: str) -> float:
    """題名・抜粋に、検索の言葉のかけらが出てくる割合（かけらがない検索は 1）。"""
    gs = grams(query)
    if not gs:
        return 1.0
    body = _norm(text)
    return sum(g in body for g in gs) / len(gs)


def relevant(query: str, text: str) -> bool:
    """検索の結果が検索の言葉と関係あるか: かけらの多くが出てきて、最初の語（ふつうは対象の名前）も出てくる。
    最初の語が出てこなくても、ほとんどのかけらが出てくればよい（別の道筋の検索は、名前が最初とは限らない）。
    「あかつき 正式名称 略称」に「『お盆』は略語。正式名称があります」は関係ない。"""
    whole = score(query, text)
    if whole < MIN_SCORE:
        return False
    first = terms(query)[0] if terms(query) else ""
    return not grams(first) or score(first, text) >= 0.5 or whole >= 0.7


def foreign_wiki(url: str) -> bool:
    """日本語・英語以外の Wikipedia の記事か。"""
    m = _WIKI.match((urlparse(url).hostname or "").lower())
    return bool(m and m.group(1) and m.group(1) not in ("ja", "en"))


def wiki_query(query: str) -> str:
    """Wikipedia の検索に渡す言葉（語の後ろのひらがな「について」を落とす）。"""
    return " ".join(dict.fromkeys(w for t in terms(query) if (w := re.sub(r"[ぁ-ゟ]+$", "", t)))).strip()


def wiki_results(query: str) -> list[searxng.WebResult]:
    q = wiki_query(query)
    tried = [q, q.split()[0]] if q and " " in q else [q]
    for text in tried:
        if not text:
            continue
        try:
            pages = wikimedia.search_pages(text, limit=WIKI_RESULTS)
        except Exception:  # noqa: BLE001 - 補えなければ、補わない（不調の印は残る）
            return []
        # 記事の題が、検索の言葉の最初の語（ふつうは対象の名前）とほとんど重ならない記事は使わない
        # （「富士山 所在地」で「ふじっぴー」、「あかつき 観測目的」で「科学」の記事が返ってきた）
        name = terms(text)[0] if terms(text) else ""
        pages = [p for p in pages if not grams(name) or score(name, p.title) >= TITLE_SCORE]
        if pages:
            return [searxng.WebResult(title=f"{p.title} - Wikipedia", url=p.url, snippet=p.snippet, engines=["wikipedia-api"])
                    for p in pages]
    return []


def guard(query: str, out: searxng.WebSearchResponse) -> searxng.WebSearchResponse:
    """検索結果を確かめて直す（searxng.RESULT_GUARD）。"""
    results = [r for r in out.results if not foreign_wiki(r.url)]
    good = [r for r in results if relevant(query, f"{r.title} {r.snippet}")]
    site = _SITE.search(query)
    if site and "wikipedia.org" not in site.group(0):
        # サイトを決めた検索（site:go.jp など）は、0 件や関係のない結果がふつうにある。捨てるだけで、不調とはみなさず、
        # Wikipedia でも補わない（ほかのサイトのページの代わりにならない）
        out.results = good
        return out
    mark = NO_RESULTS if not out.results else DEGRADED if len(good) < max(1, len(results) * DEGRADED_SHARE) else ""
    if not mark:
        out.results = good
        return out
    have = {r.url for r in good}
    extra = [r for r in wiki_results(query) if r.url not in have]
    out.results = good + extra
    out.unresponsive = sorted({*out.unresponsive, mark})
    return out


def degraded(unresponsive: list[str]) -> bool:
    return any(m in unresponsive for m in MARKS)

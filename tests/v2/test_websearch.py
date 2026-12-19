"""検索結果の確かめ（v2/websearch.py）と、比較表のマスの値・一覧の別の道筋。"""

from __future__ import annotations

from research_agent.tools import searxng
from research_agent.v2 import report, websearch


def _r(title: str, url: str = "https://example.com/", snippet: str = "") -> searxng.WebResult:
    return searxng.WebResult(title=title, url=url, snippet=snippet, engines=["bing"])


def test_grams_skip_particles_and_site():
    assert websearch.grams("奥穂高岳について（標高） site:ja.wikipedia.org") == ["奥穂", "穂高", "高岳", "標高"]
    assert websearch.grams("PEN EE-3 仕様") == ["pen", "ee-3", "仕様"]


def test_relevant_results_are_kept_and_junk_dropped(monkeypatch):
    monkeypatch.setattr(websearch, "wiki_results", lambda q: (_ for _ in ()).throw(AssertionError("補わない")))
    out = searxng.WebSearchResponse(results=[
        _r("奥穂高岳 - Wikipedia", snippet="標高 3,190 m"), _r("穂高岳山荘 奥穂高岳の登山", snippet="標高"),
        _r("YouTube"), _r("仙台89ERS")])
    got = websearch.guard("奥穂高岳 標高", out)
    assert [r.title for r in got.results] == ["奥穂高岳 - Wikipedia", "穂高岳山荘 奥穂高岳の登山"]
    assert not websearch.degraded(got.unresponsive)


def test_junk_results_mark_degraded_and_fall_back_to_wikipedia(monkeypatch):
    wiki = [_r("奥穂高岳 - Wikipedia", "https://ja.wikipedia.org/wiki/%E5%A5%A5")]
    asked = []
    monkeypatch.setattr(websearch, "wiki_results", lambda q: asked.append(q) or wiki)
    out = searxng.WebSearchResponse(results=[_r("YouTube"), _r("Google 翻訳"), _r("小倉競馬場 JRA")], unresponsive=["brave"])
    got = websearch.guard("奥穂高岳 標高", out)
    assert [r.title for r in got.results] == ["奥穂高岳 - Wikipedia"]
    assert websearch.degraded(got.unresponsive) and "brave" in got.unresponsive
    assert asked == ["奥穂高岳 標高"]


def test_no_results_fall_back_but_site_searches_do_not(monkeypatch):
    monkeypatch.setattr(websearch, "wiki_results", lambda q: [_r("京都大学 - Wikipedia", "https://ja.wikipedia.org/wiki/x")])
    got = websearch.guard("京都大学 総長", searxng.WebSearchResponse(results=[]))
    assert len(got.results) == 1 and websearch.NO_RESULTS in got.unresponsive
    got = websearch.guard("京都大学 総長 site:go.jp", searxng.WebSearchResponse(results=[]))
    assert got.results == [] and not websearch.degraded(got.unresponsive)      # サイトを決めた検索の 0 件はふつう


def test_foreign_wikipedia_is_dropped(monkeypatch):
    monkeypatch.setattr(websearch, "wiki_results", lambda q: [])
    out = searxng.WebSearchResponse(results=[
        _r("任天堂 - 維基大典", "https://zh-classical.wikipedia.org/wiki/x", "任天堂 設立"),
        _r("任天堂 - Wikipedia", "https://ja.wikipedia.org/wiki/x", "任天堂 設立"),
        _r("Nintendo - Wikipedia", "https://en.wikipedia.org/wiki/Nintendo", "任天堂 設立")])
    got = websearch.guard("任天堂 設立", out)
    assert [r.url for r in got.results] == ["https://ja.wikipedia.org/wiki/x", "https://en.wikipedia.org/wiki/Nintendo"]


def test_wiki_query_drops_trailing_hiragana():
    assert websearch.wiki_query("奥穂高岳について（標高・所在地）") == "奥穂高岳 標高 所在地"
    assert websearch.wiki_query("日本の世界自然遺産 一覧") == "日本の世界自然遺産 一覧"


def test_guard_is_off_by_default_and_on_when_set(monkeypatch):
    raw = searxng.WebSearchResponse(results=[_r("YouTube")])
    monkeypatch.setattr(searxng, "_web_search", lambda *a: raw)
    assert searxng.web_search("http://x", "奥穂高岳 標高").results == raw.results       # V1.0 はそのまま
    monkeypatch.setattr(websearch, "wiki_results", lambda q: [])
    token = searxng.RESULT_GUARD.set(websearch.guard)
    try:
        assert searxng.web_search("http://x", "奥穂高岳 標高").results == []
    finally:
        searxng.RESULT_GUARD.reset(token)


def test_cell_value_keeps_only_the_value():
    assert report.cell_value("北岳の標高は3,193メートルである") == "3,193メートル"
    assert report.cell_value("本社所在地は東京都港区港南一丁目7番1号") == "東京都港区港南一丁目7番1号"
    assert report.cell_value("ESAとJAXAによる日欧共同の水星探査計画である") == "ESAとJAXAによる日欧共同の水星探査計画"
    assert report.cell_value("3776.14メートル") == "3776.14メートル"


# ---- 2026-12-19 の本物の環境のテストで見つかった問題 ----

def test_single_request_items_become_focus_and_aliases_are_kept():
    from research_agent.v2 import stages
    out = {"shape": "single", "targets": [], "compare": ["高さ", "開業した年"], "aliases": ["Mercury", "水星", ""]}
    r = stages.analyze(out, [], 10, "東京タワーの高さと開業した年")
    assert r["focus"] == ["高さ", "開業した年"] and r["compare"] == [] and r["aliases"] == ["Mercury", "水星"]


def test_identified_named_targets_drop_noise_assumptions_and_blank_candidates():
    from research_agent.v2.graph import Flow
    ts = {"target": {"id": "Q1", "label": "奥穂高岳", "description": "mountain in Japan"},
          "candidates": [{"id": "Q1", "label": "奥穂高岳", "description": "mountain in Japan"},
                         {"id": "Q2", "label": "奥穂高岳", "description": "山小屋"}, {"id": "Q3", "label": "奥穂高岳", "description": ""}],
          "assumptions": ["依頼の内容から「奥穂高岳（mountain in Japan）」のことと判断して調べました。", "ほかの前提"]}
    Flow._tidy_identified({"shape": "compare"}, ts, "奥穂高岳")
    assert ts["assumptions"] == ["ほかの前提"] and [c["id"] for c in ts["candidates"]] == ["Q1", "Q2"]
    single = {**ts, "assumptions": ["「富士山」は一般に「富士山（日本の山）」を指すため、それとして調べました。"]}
    Flow._tidy_identified({"shape": "single"}, single, "富士山")
    assert len(single["assumptions"]) == 1                                   # 単一の対象の依頼では、判断を書く（V1.0 と同じ）


def test_disambiguation_pages_are_not_asked_about():
    from research_agent.v2.graph import DISAMBIGUATION
    assert DISAMBIGUATION.search("同じ名前の別のもの（富士という名称を持つ人名・企業・作品などの曖昧さ回避ページ）")
    assert not DISAMBIGUATION.search("富士山（静岡県の山）とは別の、富士山（山梨県の地名）")


def test_report_prompt_gets_the_v2_rules():
    from research_agent.agent import prompts as v1p
    from research_agent.v2 import prompts as v2p
    from research_agent.v2.nodes import V2Nodes

    class Fake:
        def __init__(self):
            self.systems = []

        def chat_text(self, system, user, **k):
            self.systems.append(system)
            return "本文"

    nodes = V2Nodes.__new__(V2Nodes)
    nodes.llm = Fake()
    nodes._llm("report").chat_text(v1p.RESPOND_SYSTEM, "材料")
    nodes._llm("report").chat_text("ほかのプロンプト", "材料")
    nodes._llm("decide").chat_text(v1p.RESPOND_SYSTEM, "材料")
    assert nodes.llm.systems == [v2p.RESPOND_SYSTEM, "ほかのプロンプト", v1p.RESPOND_SYSTEM]
    assert "差が 1% 以内" in v2p.RESPOND_SYSTEM


def test_spacecraft_have_their_own_type():
    from research_agent.agent import coverage as cov
    assert "宇宙機・計画" in cov.type_names()
    assert "打ち上げ" in [a["name"] for a in cov.aspects_for("宇宙機・計画")]


def test_hiragana_names_count_and_wiki_titles_must_share_the_name(monkeypatch):
    from research_agent.tools import wikimedia
    assert websearch.grams("あかつき 正式名称") == ["あかつき", "正式", "式名", "名称"]
    assert not websearch.relevant("あかつき 正式名称 略称", "「お盆」は略語。正式名称があります")
    assert websearch.relevant("あかつき 正式名称 略称", "金星探査機あかつきの正式名称は PLANET-C")
    monkeypatch.setattr(wikimedia, "search_pages", lambda q, limit=5: [
        wikimedia.WikiPage("ふじっぴー", "https://ja.wikipedia.org/wiki/a", "富士山 所在地"),
        wikimedia.WikiPage("富士山", "https://ja.wikipedia.org/wiki/b", "所在地")])
    assert [r.title for r in websearch.wiki_results("富士山 所在地")] == ["富士山 - Wikipedia"]


def test_targets_without_an_item_still_read_the_matching_encyclopedia_article(monkeypatch):
    from research_agent.tools import wikimedia
    from research_agent.v2.graph import Flow
    monkeypatch.setattr(wikimedia, "search_pages", lambda q, limit=5: [
        wikimedia.WikiPage("あかつき (列車)", "https://ja.wikipedia.org/wiki/x", ""),
        wikimedia.WikiPage("金星探査機あかつき", "https://ja.wikipedia.org/wiki/a", "")])
    ts = {"target": {"id": "", "label": "金星探査機あかつき"}, "reading_list": ["https://blog.example.com/1"]}
    Flow._encyclopedia(ts)
    assert ts["reading_list"][0] == "https://ja.wikipedia.org/wiki/a" and "https://blog.example.com/1" in ts["reading_list"]
    short = {"target": {"id": "", "label": "あかつき", "description": "金星探査機"}, "reading_list": []}
    monkeypatch.setattr(wikimedia, "search_pages", lambda q, limit=5: [
        wikimedia.WikiPage("あかつき", "https://ja.wikipedia.org/wiki/z", "あかつき は、以下のものを指す"),
        wikimedia.WikiPage("あかつき (列車)", "https://ja.wikipedia.org/wiki/x", ""),
        wikimedia.WikiPage("あかつき (探査機)", "https://ja.wikipedia.org/wiki/y", "")])
    Flow._encyclopedia(short)
    assert short["reading_list"] == ["https://ja.wikipedia.org/wiki/y"]     # 説明の合う記事だけ（括弧のない題は曖昧さ回避）
    other = {"target": {"id": "", "label": "ベピコロンボ"}, "reading_list": []}
    Flow._encyclopedia(other)
    assert other["reading_list"] == []                                     # 名前の違う記事は読まない

"""robots.txt（RFC 9309）: ページと画像の取得では各サイトの robots.txt を守る。公開 API には当てない。"""

from __future__ import annotations

import httpx
import pytest

import http_mock
from research_agent.tools import fetch, http, images
from research_agent.tools.http import parse_robots, robots_allows

HTML = "<html><head><title>t</title></head><body><p>" + "本文。" * 200 + "</p></body></html>"


def site(robots: str | int | Exception, pages: dict[str, httpx.Response] | None = None):
    """robots.txt の返事（本文・状態コード・例外）と、ページの返事を決めた handler。"""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            if isinstance(robots, Exception):
                raise robots
            if isinstance(robots, int):
                return httpx.Response(robots)
            return httpx.Response(200, text=robots)
        return (pages or {}).get(str(request.url)) or httpx.Response(200, html=HTML)
    return handler


def test_the_longest_matching_rule_wins_and_allow_wins_a_tie():
    rules = parse_robots("User-agent: *\nDisallow: /private\nAllow: /private/ok\nDisallow: /*.pdf$\nAllow: /same\nDisallow: /same\n")
    assert not robots_allows(rules, "/private/x")
    assert robots_allows(rules, "/private/ok/1")
    assert not robots_allows(rules, "/a.pdf") and robots_allows(rules, "/a.pdf?x=1")
    assert robots_allows(rules, "/same") and robots_allows(rules, "/")
    assert robots_allows(parse_robots("User-agent: *\nDisallow: /\n"), "/robots.txt")


def test_a_group_naming_this_app_replaces_the_star_group():
    text = ("User-agent: Googlebot\nDisallow: /\n\n"
            "User-agent: Research-Agent\nUser-agent: other\nDisallow: /no\n\n"
            "User-agent: *\nDisallow: /all\n")
    assert parse_robots(text) == [(False, "/no")]
    assert parse_robots("User-agent: *\nDisallow:\n") == []                     # 空の Disallow は何も断らない
    assert parse_robots("# no groups\nDisallow: /x\n") == []                    # グループの外の規則は無視


def test_a_disallowed_page_is_not_fetched_and_says_why(monkeypatch):
    sent = http_mock.install(monkeypatch, site("User-agent: *\nDisallow: /private/\n"), robots=True)
    page = fetch.fetch_page("https://example.org/private/a.html")
    assert page.reason == "サイトの robots.txt が取得を断っている"
    assert [r.url.path for r in sent] == ["/robots.txt"]                        # ページ自体には取りに行かない
    assert fetch.fetch_page("https://example.org/public.html").text                # 断っていないページは読める
    assert [r.url.path for r in sent] == ["/robots.txt", "/public.html"]        # robots.txt はサイトごとに 1 回


def test_a_disallowed_image_is_not_fetched(monkeypatch):
    sent = http_mock.install(monkeypatch, site("User-agent: research-agent\nDisallow: /img/\n"), robots=True)
    got = images.fetch_image("https://example.org/img/a.png")
    assert not got.ok and got.reason == "サイトの robots.txt が取得を断っている"
    assert [r.url.path for r in sent] == ["/robots.txt"]


def test_a_redirect_target_is_checked_against_its_own_site(monkeypatch):
    pages = {"https://a.example/go": httpx.Response(302, headers={"location": "https://b.example/secret"})}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            body = "User-agent: *\nDisallow: /secret\n" if request.url.host == "b.example" else ""
            return httpx.Response(200, text=body)
        return pages.get(str(request.url)) or httpx.Response(200, html=HTML)

    sent = http_mock.install(monkeypatch, handler, robots=True)
    assert fetch.fetch_page("https://a.example/go").reason == "サイトの robots.txt が取得を断っている"
    assert [str(r.url) for r in sent] == ["https://a.example/robots.txt", "https://a.example/go", "https://b.example/robots.txt"]


@pytest.mark.parametrize(("robots", "allowed"), [
    (404, True),                                          # robots.txt がない: 断っていない
    (403, True),
    (503, False),                                         # サーバーの失敗: しばらく全体を断られたものとする（RFC 9309）
    (httpx.ConnectError("down"), False),
])
def test_missing_and_unreachable_robots_txt(monkeypatch, robots, allowed):
    http_mock.install(monkeypatch, site(robots), robots=True)
    page = fetch.fetch_page("https://example.org/a.html")
    assert (page.reason == "") == allowed, page.reason


def test_public_apis_do_not_read_robots_txt(monkeypatch):
    sent = http_mock.install(monkeypatch, site("User-agent: *\nDisallow: /\n"), robots=True)
    assert http.get("https://www.wikidata.org/w/api.php", params={"action": "wbgetentities"}).status_code == 200
    assert [r.url.path for r in sent] == ["/w/api.php"]


def test_it_can_be_turned_off(monkeypatch):
    sent = http_mock.install(monkeypatch, site("User-agent: *\nDisallow: /\n"), robots=False)
    assert fetch.fetch_page("https://example.org/a.html").reason == ""
    assert [r.url.path for r in sent] == ["/a.html"]

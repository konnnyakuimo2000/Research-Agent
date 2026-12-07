"""値の照合: 事実の文に出てくる数・年が、根拠の引用の中に実際にあるかを確かめる（仕様書 3.4.3）。

V1.0 は「引用が本文にあるか」だけを確かめていたので、引用は正しいのに、事実の文の数値が引用と違う（LLM の写し間違い・
推測）ものも通っていた（画面の注記「数値や否定の意味までは確かめていない」）。V2.0 は、文の数が引用にないものを主張にしない。

確かめる数: 2 桁以上の数と、小数（「333」「2014」「4.5」「23万」の 23）。1 桁の数は名前の一部（「はやぶさ2」「第1位」）のことが
多いので確かめない。対象の名前・依頼の文に出てくる数（「iPhone 13」の 13）も確かめない。
和暦（昭和 33 年）は西暦（1958）に直して、引用の中の数に足す。全角・桁区切りのカンマはそろえてから比べる。
"""

from __future__ import annotations

import re
import unicodedata

_NUM = re.compile(r"\d+(?:\.\d+)?")
_ERA = {"明治": 1867, "大正": 1911, "昭和": 1925, "平成": 1988, "令和": 2018}
_ERA_YEAR = re.compile(r"(明治|大正|昭和|平成|令和)\s*(元|\d{1,2})\s*年")


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    return re.sub(r"(?<=\d),(?=\d{3})", "", s)          # 1,234 → 1234


def _canon(n: str) -> str:
    """数の書き方をそろえる（"07" → "7"、"4.50" → "4.5"）。"""
    if "." in n:
        n = n.rstrip("0").rstrip(".")
    return n.lstrip("0") or "0"


def numbers(text: str) -> set[str]:
    return {_canon(m) for m in _NUM.findall(_norm(text))}


def quote_numbers(quote: str) -> set[str]:
    """引用の中の数。和暦は西暦にしたものも足す。"""
    q = _norm(quote)
    out = numbers(q)
    for era, year in _ERA_YEAR.findall(q):
        out.add(str(_ERA[era] + (1 if year == "元" else int(year))))
    return out


def _checked(n: str) -> bool:
    return "." in n or len(n) >= 2


def missing_values(text: str, quote: str, ignore: list[str] | tuple[str, ...] = ()) -> list[str]:
    """事実の文にあって、引用にない数（確かめる数だけ）。空なら照合できた。ignore の文（対象の名前・依頼）に出てくる数は確かめない。"""
    skip = set().union(*(numbers(s) for s in ignore)) if ignore else set()
    have = quote_numbers(quote)
    return sorted(n for n in numbers(text) if _checked(n) and n not in skip and n not in have)


_QUANTITY = re.compile(r"(\d+(?:\.\d+)?)\s*(万|億)?\s*(km|m|kg|t|%|℃|メートル|キロメートル|人|円|ドル|年)?")


def quantity(text: str) -> tuple[float, str] | None:
    """文の最初の数量（値と単位）。食い違いの判定に使う。数がなければ None。"""
    m = _QUANTITY.search(_norm(text))
    if not m:
        return None
    v = float(m.group(1)) * {"万": 1e4, "億": 1e8}.get(m.group(2) or "", 1)
    unit = {"メートル": "m", "キロメートル": "km"}.get(m.group(3) or "", m.group(3) or "")
    if unit == "km":
        v, unit = v * 1000, "m"
    return v, unit

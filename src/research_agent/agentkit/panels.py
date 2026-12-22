"""画面のパネル（docs/oss_webui_design.md 5.2）。エージェントは、画面に出したいものを `panel` イベントでそのまま送る。

    run.panel("sources", "table", op="upsert", key="url", title="Sources",
              columns=[{"id": "title", "title": "Title"}, {"id": "url", "title": "URL", "format": "link"}],
              rows=[{"url": "https://…", "title": "…", "status": "done"}])

- widget: markdown・kv・metrics・progress・table・list・tree・graph・images
- op: set（置き換え）・append（足す）・upsert（key が同じなら直す）・remove（keys の一致を外す）・clear（空にする）
- 項目に status（planned・running・done・failed・skipped）と details（{"markdown": …} か {"kv": [...]}）を付けられる
"""

from __future__ import annotations

from collections.abc import Callable

WIDGETS = ("markdown", "kv", "metrics", "progress", "table", "list", "tree", "graph", "images")
OPS = ("set", "append", "upsert", "remove", "clear")
STATUSES = ("planned", "running", "done", "failed", "skipped")


def panel_event(id: str, widget: str, op: str = "set", *, title: str | None = None, task_id: str = "", **data) -> dict:
    """panel イベントの中身を作る（形を確かめる）。"""
    if not id:
        raise ValueError("panel id is required")
    if widget not in WIDGETS:
        raise ValueError(f"unknown widget {widget!r} (use one of {', '.join(WIDGETS)})")
    if op not in OPS:
        raise ValueError(f"unknown op {op!r} (use one of {', '.join(OPS)})")
    event = {"type": "panel", "id": id, "widget": widget, "op": op, **data}
    if title is not None:
        event["title"] = title
    if task_id:
        event["task_id"] = task_id
    return event


def emit_panel(emit: Callable[..., dict], id: str, widget: str, op: str = "set", **kw) -> dict:
    """emit(type, **data) の形の関数で、panel イベントを出す。"""
    e = panel_event(id, widget, op, **kw)
    return emit(e.pop("type"), **e)


def artifact_event(id: str, title: str, media_type: str, data, *, kind: str = "", task_id: str = "") -> dict:
    """成果物のイベント（画面は media_type で見せ方を選ぶ: text/markdown・text/csv・application/json・image/*）。"""
    event = {"type": "artifact", "id": id, "title": title, "media_type": media_type, "data": data}
    if kind:
        event["kind"] = kind
    if task_id:
        event["task_id"] = task_id
    return event

"""V2.0 のイベントの送り先: 作業（根の直下の問い）の id を、イベントの task_id に付ける（仕様書 5.6・7.1）。

V1.0 の Action（research_agent.agent.nodes）は、中で `telemetry.emitter()` を呼んでイベントを出す。V1.0 のファイルを変えずに
task_id を付けるため、V2.0 のサービスのプロセスの中でだけ、その関数を「作業の文脈（CURRENT_TASK）を読んで task_id を足す」
ものに差し替える（install）。V1.0 のサービスは別のプロセスで動くので、影響しない。
作業の文脈が空のとき（外側のノード・V1.0 の流れ）は、元の関数と同じ動きにする。
"""

from __future__ import annotations

import contextvars
from collections.abc import Iterator
from contextlib import contextmanager

from research_agent.agent import telemetry as v1

CURRENT_TASK: contextvars.ContextVar[str] = contextvars.ContextVar("research_v2_task", default="")

_original = v1.emitter


@contextmanager
def task(task_id: str) -> Iterator[None]:
    """この中で出るイベントに task_id を付ける（Action を実行するあいだ。仕様書 5.6）。"""
    token = CURRENT_TASK.set(task_id)
    try:
        yield
    finally:
        CURRENT_TASK.reset(token)


def tagged(em: v1.Emitter, task_id: str) -> v1.Emitter:
    """em が送るイベントに task_id を足した Emitter。イベントに task_id がもうあれば、それを残す。"""
    writer = em._writer
    if writer is None or not task_id:
        return em
    return v1.Emitter(lambda event: writer(event if event.get("task_id") else {**event, "task_id": task_id}))


def emitter() -> v1.Emitter:
    """今のノードの送り先。作業の文脈があれば task_id を付ける。"""
    return tagged(_original(), CURRENT_TASK.get())


def install() -> None:
    """V1.0 の Action が呼ぶ `research_agent.agent.telemetry.emitter` を、task_id を付けるものにする（何度呼んでもよい）。"""
    if v1.emitter is not emitter:
        v1.emitter = emitter


def uninstall() -> None:
    """元に戻す（テストのため）。"""
    v1.emitter = _original

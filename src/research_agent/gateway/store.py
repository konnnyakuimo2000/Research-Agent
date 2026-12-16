"""依頼の記録の置き場（docs/telemetry_enhancement_plan.md 8.3）。

- 一覧は SQLite（runs/gateway.sqlite）。エージェントの id と版、設定、状態を残す
- イベントは runs/<ID>.events.jsonl に、契約の封筒の形で 1 行ずつ書く（再生と持ち出しに使う）
- 結果（報告と成果物）は runs/<ID>.result.json
- 分ける前に作られた記録（平らなイベントの jsonl）は、起動したときに一覧に入れる（調査エージェントの記録として読む）
- files は、依頼に付けたファイル（JSON。id・名前・大きさ）。中身は gateway/files.py が持つ
- effective は、依頼を始めたときに実際に効いた設定（既定の値を含む）。前の版の記録にはない（None）
- 削除した依頼は deleted に id を残す（古い記録の取り込みで一覧に戻さないため）。ファイルを消し切れなかったときは
  cleaned = 0 のまま残し、起動のときに続きを消す
"""

from __future__ import annotations

import bisect
import json
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from research_agent.agentkit import protocol

LEGACY_AGENT, LEGACY_EXTENSION = "research", "research/v1"
RECENT_SECONDS = 600.0
LEGACY_SCAN_SECONDS = 30.0   # CLI の記録を探しにフォルダーを見る間隔
COLUMNS = ("id", "agent", "agent_version", "agent_run", "request", "status", "question", "created", "updated",
           "seconds", "events", "settings", "hidden", "models", "effective", "files")
RUN_FILES = (".events.jsonl", ".result.json", ".result.json.tmp")   # 依頼ごとのファイル（削除で消す）


def safe_id(run_id: str) -> bool:
    return bool(run_id) and len(run_id) < 80 and all(c.isalnum() or c == "-" for c in run_id)


class RunStore:
    def __init__(self, dir_: Path) -> None:
        self.dir = dir_
        dir_.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._legacy_at = 0.0
        self.db = sqlite3.connect(dir_ / "gateway.sqlite", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY, agent TEXT, agent_version TEXT, agent_run TEXT, request TEXT, status TEXT,
            question TEXT, created REAL, updated REAL, seconds REAL, events INTEGER, settings TEXT,
            hidden INTEGER DEFAULT 0, models TEXT DEFAULT '{}')""")
        # 前の版の記録（models・effective・files の列がない）に列を足す
        have = {r[1] for r in self.db.execute("PRAGMA table_info(runs)").fetchall()}
        for column, ddl in (("models", "TEXT DEFAULT '{}'"), ("effective", "TEXT"), ("files", "TEXT")):
            if column not in have:
                self.db.execute(f"ALTER TABLE runs ADD COLUMN {column} {ddl}")
        self.db.execute("CREATE TABLE IF NOT EXISTS deleted (id TEXT PRIMARY KEY, at REAL, cleaned INTEGER DEFAULT 0)")
        self.db.commit()
        self.cleanup_deleted()
        self.import_legacy()

    # ---- 一覧 ----

    def create(self, run_id: str, agent: str, agent_version: str, agent_run: str, request: str,
               settings: dict | None = None, hidden: bool = False, models: dict | None = None,
               effective: dict | None = None, files: list[dict] | None = None) -> dict:
        now = time.time()
        row = {"id": run_id, "agent": agent, "agent_version": agent_version, "agent_run": agent_run, "request": request,
               "status": "running", "question": "", "created": now, "updated": now, "seconds": 0, "events": 0,
               "settings": json.dumps(settings or {}, ensure_ascii=False), "hidden": int(hidden),
               "models": json.dumps(models or {}, ensure_ascii=False),
               "effective": None if effective is None else json.dumps(effective, ensure_ascii=False),
               "files": json.dumps(files or [], ensure_ascii=False)}
        with self._lock:
            self.db.execute(f"INSERT INTO runs ({','.join(COLUMNS)}) VALUES ({','.join('?' * len(COLUMNS))})",
                            [row[c] for c in COLUMNS])
            self.db.commit()
        return row

    def update(self, run_id: str, **fields) -> None:
        fields["updated"] = time.time()
        with self._lock:
            self.db.execute(f"UPDATE runs SET {', '.join(f'{k} = ?' for k in fields)} WHERE id = ?",
                            [*fields.values(), run_id])
            self.db.commit()

    def get(self, run_id: str) -> dict | None:
        with self._lock:
            row = self.db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        return dict(row) if row else None

    def listing(self, limit: int = 50, statuses: tuple[str, ...] | None = None, hidden: bool = False) -> list[dict]:
        """hidden=True なら、画面の一覧に出さない依頼（Open WebUI から始めたもの）も含める（立ち上げ直しの復旧用）。"""
        self.import_legacy()          # CLI（scripts/agent.py）で実行した調査も一覧に出す
        sql, args = ("SELECT * FROM runs WHERE 1 = 1" if hidden else "SELECT * FROM runs WHERE hidden = 0"), []
        if statuses:
            sql += f" AND status IN ({','.join('?' * len(statuses))})"
            args += list(statuses)
        with self._lock:
            rows = self.db.execute(sql + " ORDER BY created DESC LIMIT ?", [*args, limit]).fetchall()   # ID は時刻帯で前後するので、作った時刻の順
        return [dict(r) for r in rows]

    def files_in_use(self) -> set[str]:
        """どれかの依頼に付いているファイルの id。"""
        with self._lock:
            rows = self.db.execute("SELECT files FROM runs WHERE files IS NOT NULL AND files != '[]'").fetchall()
        return {f.get("id", "") for r in rows for f in json.loads(r[0] or "[]")}

    # ---- 削除 ----

    def delete(self, run_id: str) -> bool:
        """一覧・イベント・結果を消す。先に削除の印を残し、それから行とファイルを消す（途中で止まっても、
        起動のときの cleanup_deleted が続きを消す。古い記録の取り込みは、印のある id を一覧に戻さない）。
        ファイルを消し切れたら True。"""
        with self._lock:
            self.db.execute("INSERT OR REPLACE INTO deleted (id, at, cleaned) VALUES (?, ?, 0)", (run_id, time.time()))
            self.db.execute("DELETE FROM runs WHERE id = ?", (run_id,))
            self.db.commit()
        return self._remove_files(run_id)

    def is_deleted(self, run_id: str) -> bool:
        with self._lock:
            return self.db.execute("SELECT 1 FROM deleted WHERE id = ?", (run_id,)).fetchone() is not None

    def cleanup_deleted(self) -> int:
        """消し切れなかった依頼のファイルを消し直す。消し切れた数を返す。"""
        with self._lock:
            ids = [r[0] for r in self.db.execute("SELECT id FROM deleted WHERE cleaned = 0").fetchall()]
        return sum(self._remove_files(i) for i in ids)

    def _remove_files(self, run_id: str) -> bool:
        if not safe_id(run_id):
            return False
        ok = True
        for suffix in RUN_FILES:
            try:
                (self.dir / f"{run_id}{suffix}").unlink(missing_ok=True)
            except OSError:
                ok = False                       # 開いているなどで消せない（後で消し直す）
        if ok:
            with self._lock:
                self.db.execute("UPDATE deleted SET cleaned = 1 WHERE id = ?", (run_id,))
                self.db.commit()
        return ok

    # ---- イベントと結果 ----

    def events_path(self, run_id: str) -> Path:
        return self.dir / f"{run_id}.events.jsonl"

    def append(self, run_id: str, env: dict) -> None:
        with open(self.events_path(run_id), "a", encoding="utf-8") as f:
            f.write(json.dumps(env, ensure_ascii=False, default=str) + "\n")

    def events(self, run_id: str) -> list[dict]:
        """記録したイベント（封筒の形）。分ける前の記録も、封筒の形にして返す。"""
        path = self.events_path(run_id)
        if not safe_id(run_id) or not path.exists():
            return []
        out = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(protocol.to_v1(json.loads(line), run_id, LEGACY_EXTENSION))
            except (json.JSONDecodeError, AttributeError):
                continue
        return out

    def save_result(self, run_id: str, result: dict) -> None:
        """結果を一時ファイルに書いてから置き換える（書いている途中で止まっても、壊れた結果を残さない）。"""
        path = self.dir / f"{run_id}.result.json"
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        tmp.replace(path)

    def result(self, run_id: str) -> dict | None:
        path = self.dir / f"{run_id}.result.json"
        if not safe_id(run_id) or not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    # ---- 分ける前の記録 ----

    def import_legacy(self, force: bool = False) -> int:
        """CLI で実行した調査の記録を一覧に入れる。フォルダーを見るのは LEGACY_SCAN_SECONDS に 1 回まで
        （Windows の Docker のフォルダー共有では、100 個ほどのファイルを見るのに 2 秒かかり、一覧を開くたびに待たせていた）。"""
        now = time.time()
        if not force and now - self._legacy_at < LEGACY_SCAN_SECONDS:
            return 0
        self._legacy_at = now
        with self._lock:
            known = {r[0] for r in self.db.execute("SELECT id FROM runs UNION SELECT id FROM deleted").fetchall()}
        n = 0
        for path in sorted(self.dir.glob("*.events.jsonl")):
            run_id = path.name.removesuffix(".events.jsonl")
            if run_id in known or not safe_id(run_id):
                continue
            lines = path.read_text(encoding="utf-8").splitlines()
            try:
                first, last = json.loads(lines[0]), json.loads(lines[-1])
            except (IndexError, json.JSONDecodeError):
                continue
            first, last = protocol.to_v1(first, run_id), protocol.to_v1(last, run_id)
            status = {"run.end": "done", "run.error": "error", "run.cancelled": "cancelled"}.get(last["type"], "stopped")
            mtime = path.stat().st_mtime
            if status == "stopped" and time.time() - mtime < RECENT_SECONDS:
                continue                  # CLI でまだ動いているかもしれない（終わってから入れる）
            with self._lock:
                self.db.execute(f"INSERT INTO runs ({','.join(COLUMNS)}) VALUES ({','.join('?' * len(COLUMNS))})",
                                [run_id, LEGACY_AGENT, "", "", first["data"].get("request", ""), status, "", mtime,
                                 mtime, last.get("t", 0), last.get("seq", 0), "{}", 0, "{}", None, "[]"])
                self.db.commit()
            n += 1
        return n


@dataclass
class Feed:
    """動いている依頼のイベント（画面に配るため、メモリにも持つ）。"""
    events: list[dict] = field(default_factory=list)
    finished: bool = False
    relaying: bool = False
    generation: int = 0          # 中継をつなぎ直すたびに増やす（古い中継は、目が覚めたら自分で抜ける）
    seen: float = 0.0            # 中継がエージェントから最後に何か（イベント・生存の合図）を受け取った時刻
    failed_since: float = 0.0    # エージェントから受け取れなくなった時刻（中継を作り直しても引き継ぐ。受け取れたら 0）
    condition: threading.Condition = field(default_factory=threading.Condition)
    seqs: list[int] = field(default_factory=list)   # events の通番（増える順）。読む位置を二分探索で見つける
    scanned: int = 0             # wait_after が見たイベントの延べ件数（配信の重さを測るため）

    @property
    def last_seq(self) -> int:
        return self.events[-1]["seq"] if self.events else 0

    def add(self, env: dict) -> None:
        with self.condition:
            self.events.append(env)
            self.seqs.append(env["seq"])
            self.condition.notify_all()

    def finish(self) -> None:
        with self.condition:
            self.finished = True
            self.condition.notify_all()

    def wait_after(self, seq: int, timeout: float) -> list[dict]:
        """seq より後のイベント。なければ timeout 秒まで待つ。

        通番は増える順に並んでいるので、読む位置を二分探索で見つけ、新しい分だけを返す。前は読むたびに全件を
        なめていたので、1 件ずつ 1,000 件を配ると延べ 500,500 件を見ていた（再レビュー）。"""
        with self.condition:
            new = self._after(seq)
            if not new and not self.finished:
                self.condition.wait(timeout)
                new = self._after(seq)
            return new

    def _after(self, seq: int) -> list[dict]:
        new = self.events[bisect.bisect_right(self.seqs, seq):]
        self.scanned += len(new)
        return new

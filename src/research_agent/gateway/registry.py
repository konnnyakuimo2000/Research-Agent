"""つなぐエージェントの一覧（config/agents.toml）と、契約の API を呼ぶ部品。

エージェントを足すときは、サービスを足して config/agents.toml に 1 項目足す。
接続先は環境変数（url_env）で替えられる（Docker の中と、この PC で動かすときで違うため）。
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import tomllib
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

import httpx

from research_agent.agentkit import protocol

log = logging.getLogger(__name__)

MANIFEST_TTL = 60.0
# エージェントは 15 秒ごとに ping を送る。その 4 倍待っても何も来なければ、つなぎ直す
TIMEOUT = httpx.Timeout(15, read=60)


@dataclass
class AgentEntry:
    id: str
    url: str
    key: str = ""
    openai_model: str = ""      # OpenAI 互換の入口（Open WebUI）に出すモデル名。空なら出さない
    background: bool = False    # Open WebUI の裏処理（タイトル生成など）を受け持つ
    user: bool = False          # 画面から足した（画面から外せる。設定ファイルのものは外せない）


@dataclass
class AgentClient:
    entry: AgentEntry
    http: httpx.Client
    _manifest: dict | None = None
    _manifest_at: float = 0.0
    error: str = ""
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def id(self) -> str:
        return self.entry.id

    def _url(self, path: str) -> str:
        return self.entry.url.rstrip("/") + "/agent/v1" + path

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.entry.key}"} if self.entry.key else {}

    def _call(self, method: str, path: str, body: dict | None = None) -> dict:
        r = self.http.request(method, self._url(path), json=body, headers=self._headers())
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text)
            except ValueError:
                detail = r.text
            raise AgentError(r.status_code, str(detail))
        return r.json()

    def manifest(self, refresh: bool = False) -> dict | None:
        """名乗り。つながらなければ、前に受け取ったもの（なければ None）。"""
        with self._lock:
            if self._manifest and not refresh and time.time() - self._manifest_at < MANIFEST_TTL:
                return self._manifest
        try:
            m = self._call("GET", "/manifest")
            with self._lock:
                self._manifest, self._manifest_at, self.error = m, time.time(), ""
        except (httpx.HTTPError, AgentError) as e:
            self.error = f"{type(e).__name__}: {e}"
        return self._manifest

    def health(self) -> dict:
        return self._call("GET", "/health")

    def ui_file(self, path: str) -> bytes:
        """画面のプラグインのファイル（名乗りの ui.plugin。/agent/v1/ui/ の下だけ）。"""
        if not path.startswith("/agent/v1/ui/") or ".." in path:
            raise AgentError(404, "not a UI file")
        r = self.http.get(self.entry.url.rstrip("/") + path, headers=self._headers())
        if r.status_code >= 400:
            raise AgentError(r.status_code, r.text[:200])
        return r.content

    def start(self, input: dict, settings: dict | None = None, models: dict | None = None) -> dict:
        return self._call("POST", "/runs", {"input": input, "settings": settings or {}, "models": models or {}})

    def answer(self, run_id: str, text: str) -> dict:
        return self._call("POST", f"/runs/{run_id}/input", {"kind": "answer", "text": text})

    def control(self, run_id: str, action: str) -> dict:
        return self._call("POST", f"/runs/{run_id}/control", {"action": action})

    def add_file(self, file_id: str, name: str, media_type: str, data: bytes) -> dict:
        """ファイルをエージェントに渡す（取り出しに時間がかかるので、待ちは長め）。"""
        r = self.http.request("POST", self._url("/files"), content=data, timeout=90,
                              headers={**self._headers(), "X-File-Id": file_id, "X-File-Name": quote(name),
                                       "Content-Type": media_type})
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text)
            except ValueError:
                detail = r.text
            raise AgentError(r.status_code, str(detail))
        return r.json()

    def delete_file(self, file_id: str) -> None:
        self._call("DELETE", f"/files/{file_id}")

    def result(self, run_id: str) -> dict:
        return self._call("GET", f"/runs/{run_id}/result")

    def events(self, run_id: str, after: int = 0) -> Iterator[tuple[str, dict]]:
        """イベントの流れ。("message", 封筒) と、("end" | "rest" | "missing", 中身) を返す。"""
        with self.http.stream("GET", self._url(f"/runs/{run_id}/events"), params={"after": after},
                              headers=self._headers()) as r:
            if r.status_code >= 400:
                raise AgentError(r.status_code, r.read().decode(errors="ignore"))
            yield from protocol.read_sse(r.iter_lines())


class AgentError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(f"{status} {detail}")
        self.status, self.detail = status, detail


def load_entries(path: Path) -> list[AgentEntry]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    out = []
    for a in data.get("agents", []):
        url = os.getenv(a.get("url_env", ""), "") or a.get("url", "")
        key = os.getenv(a.get("key_env", ""), "")
        out.append(AgentEntry(a["id"], url, key, a.get("openai_model", ""), bool(a.get("background", False))))
    return out


class Registry:
    def __init__(self, clients: list[AgentClient]) -> None:
        self.clients = {c.id: c for c in clients}
        self.default = clients[0].id if clients else ""
        self.book: Path | None = None             # 画面から足したエージェントの置き場（use_book で決める）
        self.http: httpx.Client | None = next((c.http for c in clients), None)
        self._lock = threading.Lock()

    # ---- 画面から足す・外す（docs/oss_webui_design.md 4.1） ----

    def use_book(self, path: Path, http: httpx.Client | None = None) -> None:
        """画面から足したエージェントを読み、これからも残す。設定ファイルと同じ id のものは読まない。"""
        self.book, self.http = path, http or self.http or httpx.Client(trust_env=False, timeout=TIMEOUT)
        try:
            saved = json.loads(path.read_text(encoding="utf-8")).get("agents", []) if path.exists() else []
        except (OSError, ValueError) as e:
            log.warning("could not read %s (%s)", path, e)
            saved = []
        for a in saved:
            if a.get("id") and a["id"] not in self.clients:
                self._put(AgentClient(AgentEntry(a["id"], a["url"], a.get("key", ""), user=True), self.http))

    def _put(self, client: AgentClient) -> None:
        self.clients[client.id] = client
        if not self.default:
            self.default = client.id

    def _save(self) -> None:
        if not self.book:
            return
        self.book.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.book.with_suffix(".tmp")
        tmp.write_text(json.dumps({"agents": [{"id": c.id, "url": c.entry.url, "key": c.entry.key}
                                              for c in self.clients.values() if c.entry.user]}, ensure_ascii=False),
                       encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)                  # エージェントの鍵が入る
        except OSError:
            pass
        tmp.replace(self.book)

    def add(self, url: str, key: str = "", http: httpx.Client | None = None) -> AgentClient:
        """URL のエージェントの名乗りを読んで確かめてから足す。id は名乗りの id（重なれば番号を足す）。"""
        url = (url or "").strip().rstrip("/")
        if not url.startswith(("http://", "https://")):
            raise AgentError(400, "The URL must start with http:// or https://")
        if any(c.entry.url.rstrip("/") == url for c in self.clients.values()):
            raise AgentError(409, f"{url} is already registered")
        probe = AgentClient(AgentEntry("new", url, key.strip(), user=True), http or self.http or httpx.Client(trust_env=False, timeout=TIMEOUT))
        try:
            manifest = probe._call("GET", "/manifest")
        except httpx.HTTPError as e:
            raise AgentError(502, f"Cannot reach {url} ({type(e).__name__})") from None
        if not isinstance(manifest, dict) or not manifest.get("id"):
            raise AgentError(502, f"{url} did not return an agent manifest (GET /agent/v1/manifest)")
        with self._lock:
            base = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(manifest["id"]))[:40] or "agent"
            aid, n = base, 2
            while aid in self.clients:
                aid, n = f"{base}-{n}", n + 1
            probe.entry.id = aid
            probe._manifest, probe._manifest_at = manifest, time.time()
            self._put(probe)
            self._save()
        return probe

    def remove(self, agent_id: str) -> None:
        with self._lock:
            c = self.clients.get(agent_id)
            if c is None:
                raise KeyError(agent_id)
            if not c.entry.user:
                raise AgentError(409, "Agents from config/agents.toml cannot be removed here")
            del self.clients[agent_id]
            if self.default == agent_id:
                self.default = next(iter(self.clients), "")
            self._save()

    @classmethod
    def from_file(cls, path: Path, http: httpx.Client | None = None) -> "Registry":
        http = http or httpx.Client(trust_env=False, timeout=TIMEOUT)
        reg = cls([AgentClient(e, http) for e in load_entries(path)] if path.exists() else [])   # なければ画面から足す
        reg.http = http
        return reg

    def get(self, agent_id: str) -> AgentClient:
        client = self.clients.get(agent_id or self.default)
        if client is None:
            raise KeyError(agent_id)
        return client

    def by_openai_model(self, model: str) -> AgentClient | None:
        return next((c for c in self.clients.values() if c.entry.openai_model and c.entry.openai_model == model), None)

    def background(self) -> AgentClient | None:
        return next((c for c in self.clients.values() if c.entry.background), None)

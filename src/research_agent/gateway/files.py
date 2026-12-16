"""添付したファイル（docs/research_agent_v2_spec.md 6.3）。

- 置き場は runs/.files/<id>/（data と meta.json）。<id> は乱数で、ファイル名は置き場の名前に使わない
- 受け取ったら形式を中身で見分け、エージェントに渡して、取り出しの結果（ページ数・警告）を返す
- 依頼を消すと、その依頼だけが使っていたファイルも消す。使われないまま 24 時間たったものは見張りが消す
"""

from __future__ import annotations

import json
import logging
import shutil
import time
import uuid
from pathlib import Path

import httpx

from research_agent.gateway.registry import AgentClient, AgentError, Registry
from research_agent.gateway.store import RunStore
from research_agent.tools import files as file_tools

log = logging.getLogger(__name__)

UNUSED_SECONDS = 24 * 3600


class FileRejected(ValueError):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status


def _name(name: str) -> str:
    """画面に出す名前（道筋と制御文字を除く）。"""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    return "".join(c for c in base if c.isprintable()).strip()[:200] or "資料"


class GatewayFiles:
    max_bytes = file_tools.MAX_BYTES

    def __init__(self, registry: Registry, store: RunStore) -> None:
        self.registry, self.store = registry, store
        self.dir: Path = store.dir / ".files"

    def _meta(self, file_id: str) -> dict | None:
        if not file_tools.safe_file_id(file_id):
            return None
        try:
            return json.loads((self.dir / file_id / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def add(self, agent_id: str, name: str, data: bytes) -> dict:
        client = self.registry.get(agent_id)
        self._accepts(client.manifest())
        try:
            kind = file_tools.sniff(data)
        except file_tools.FileError as e:
            raise FileRejected(415, str(e)) from None
        file_id, name, media = uuid.uuid4().hex, _name(name), file_tools.MEDIA[kind]
        try:
            info = client.add_file(file_id, name, media, data)
        except AgentError as e:
            raise FileRejected(e.status if e.status in (400, 413, 415) else 502, e.detail) from None
        except httpx.HTTPError as e:
            raise FileRejected(503, f"エージェントにファイルを渡せませんでした（{type(e).__name__}）") from None
        meta = {"id": file_id, "name": name, "size": len(data), "media_type": media, "agent": client.id,
                "created": time.time(), **{k: info.get(k) for k in ("kind", "pages", "units", "chars", "warnings")}}
        folder = self.dir / file_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "data").write_bytes(data)
        (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        return meta

    @staticmethod
    def _accepts(manifest: dict | None) -> None:
        if not manifest or "files" not in manifest.get("capabilities", []):
            raise FileRejected(400, "このエージェントはファイルを受け付けません")

    def attach(self, client: AgentClient, manifest: dict, ids: list[str]) -> list[dict]:
        """依頼に付けるファイル（id・名前・大きさ）。数と合計の上限、渡した先のエージェントを確かめる。"""
        if not ids:
            return []
        self._accepts(manifest)
        ids = list(dict.fromkeys(ids))
        metas = [self._meta(i) for i in ids]
        if any(m is None for m in metas):
            raise FileRejected(400, "添付したファイルが見つかりません。添付し直してください")
        if any(m["agent"] != client.id for m in metas):
            raise FileRejected(400, "ファイルは別のエージェントに渡したものです。添付し直してください")
        if len(metas) > file_tools.MAX_FILES:
            raise FileRejected(400, f"1 つの依頼に付けられるのは {file_tools.MAX_FILES} 件までです")
        if sum(m["size"] for m in metas) > file_tools.MAX_TOTAL_BYTES:
            raise FileRejected(400, f"ファイルの合計は {file_tools.MAX_TOTAL_BYTES // 1024 // 1024} MB までです")
        return [{"id": m["id"], "name": m["name"], "size": m["size"]} for m in metas]

    def read(self, file_id: str) -> tuple[dict, bytes] | None:
        meta = self._meta(file_id)
        if meta is None:
            return None
        try:
            return meta, (self.dir / file_id / "data").read_bytes()
        except OSError:
            return None

    def discard(self, file_id: str) -> dict:
        """添付を外した: どの依頼にも使っていないファイルを消す。"""
        if self._meta(file_id) is None:
            raise FileRejected(404, "このファイルはありません")
        if file_id in self.store.files_in_use():
            raise FileRejected(409, "依頼に使っているファイルは、依頼を削除すると消えます")
        self._remove(file_id)
        return {"id": file_id, "deleted": True}

    def remove_unused(self, files: list[dict]) -> None:
        """消した依頼のファイルのうち、ほかの依頼が使っていないもの。"""
        if files:
            used = self.store.files_in_use()
            for f in files:
                if f.get("id") not in used:
                    self._remove(f.get("id", ""))

    def sweep(self, now: float | None = None) -> list[str]:
        if not self.dir.exists():
            return []
        now, used, removed = now or time.time(), None, []
        for folder in self.dir.iterdir():
            meta = self._meta(folder.name)
            if now - ((meta or {}).get("created") or folder.stat().st_mtime) < UNUSED_SECONDS:
                continue
            used = self.store.files_in_use() if used is None else used
            if folder.name not in used:
                self._remove(folder.name)
                removed.append(folder.name)
        return removed

    def _remove(self, file_id: str) -> None:
        if not file_tools.safe_file_id(file_id):
            return
        meta = self._meta(file_id) or {}
        client = self.registry.clients.get(meta.get("agent", ""))
        if client is not None:
            try:
                client.delete_file(file_id)
            except (httpx.HTTPError, AgentError) as e:
                # 中身だけ先に消し、meta.json を残す（エージェントにつながったら、見張りの sweep が続きを消す）
                log.warning("could not delete file %s from the agent: %s", file_id, e)
                (self.dir / file_id / "data").unlink(missing_ok=True)
                return
        shutil.rmtree(self.dir / file_id, ignore_errors=True)

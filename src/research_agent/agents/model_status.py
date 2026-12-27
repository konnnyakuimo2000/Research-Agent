"""エージェントの health に出す「モデルにつながるか」。

窓口を使うときは窓口の /health を見る（既定のモデルの状態）。使わないときは LLM サーバーの /models を直接見る。
モデルがまだない（外部の API だけの環境で、画面から足していない）ときは、足し方を出す。
つながらないときの手がかりは、外部の API なら鍵とネットワーク、ローカル・研究室のサーバーなら接続（研究室なら VPN）。
"""

from __future__ import annotations

import time

from research_agent.config import Settings

# 画面のチャットの上の知らせ（Agent Hub の head.noModels）と同じ文。同じ文は 1 つにまとめて出る
NO_MODEL = "使えるモデルがまだありません。「モデルを設定する」を押して、API キーを貼ってください"      # 画面（Agent Hub の head.noModels）と同じ文（同じなら 1 回だけ出る）
HINT_EXTERNAL = "API キーと外部への接続を確認"
HINT_SERVER = "モデルのサーバーへの接続を確認（研究室の LLM なら VPN）"


def model_check(settings: Settings) -> tuple[str, dict]:
    """(画面に出すモデル名, 状態の欄)。"""
    from research_agent.tools import http as http_tools

    started = time.time()
    if getattr(settings, "llm_gateway", False):
        root = settings.llm_base_url.rstrip("/").removesuffix("/v1")
        try:
            h = http_tools.get(root + "/health", timeout=8, cache=False, public=False).json()
            m = (h.get("models") or {}).get(h.get("default") or "")
            if m is None:
                return "", {"title": "既定のモデル", "hint": NO_MODEL, "ok": False, "error": "モデルなし"}
            check = {"ok": bool(m.get("ok")), **({"seconds": m["seconds"]} if "seconds" in m else {}),
                     **({"error": m["error"]} if "error" in m else {})}
            return m.get("model", ""), {"title": "既定モデルの一覧 API", "hint": HINT_EXTERNAL if m.get("external") else HINT_SERVER, **check}
        except Exception as e:  # noqa: BLE001 - つながらない理由を画面に出す
            return "", {"title": "モデルの窓口", "hint": "モデルの窓口につながらない", "ok": False, "error": type(e).__name__}
    try:
        r = http_tools.get(settings.llm_base_url.rstrip("/") + "/models", timeout=4, cache=False, public=False)
        check = {"ok": r.status_code == 200, "seconds": round(time.time() - started, 1)}
    except Exception as e:  # noqa: BLE001
        check = {"ok": False, "error": type(e).__name__}
    return settings.llm_model, {"title": "既定モデルの一覧 API", "hint": HINT_SERVER, **check}

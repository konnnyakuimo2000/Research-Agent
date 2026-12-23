"""モデルの窓口（Agent Hub の agenthub.modelgw）を、Research-Agent の実行の形（runtime.py の MODEL_MODE）に合わせて起動する。

    uvicorn --factory research_agent.model_gateway:create_app

研究室の LLM を使わないモード（external・VL_BASE_URL のない hybrid）では VL_BASE_URL を消してから窓口を作る。
config/models.toml の lab-qwen は requires_env = ["VL_BASE_URL"] なので一覧に入らず、研究室への通信も起きない。
MODEL_MODE=lab で VL_BASE_URL がないなど、モデルの設定の誤りは、日本語の理由を出して起動しない。
研究室に固有のこの判断は Research-Agent に置き、Agent Hub には汎用の requires_env だけを足した。
"""

from __future__ import annotations

import logging

from research_agent import runtime

log = logging.getLogger(__name__)


def create_app():
    rt = runtime.apply_model_mode()
    log.warning("model gateway: APP_ENV=%s MODEL_MODE=%s lab LLM=%s", rt.app_env, rt.model_mode, "on" if rt.lab_llm else "off")
    for w in rt.warnings:
        log.warning("%s", w)
    from agenthub.modelgw.app import create_app as create_model_gateway
    return create_model_gateway()

# ゲートウェイ（画面・記録・OpenAI 互換の入口）と、エージェントのサービスで同じイメージを使う。
# 何を動かすかは docker-compose.yml の command で選ぶ（既定はゲートウェイ）。--target hub で Hub だけのイメージ
# 画面（webui/）は Node の段でビルドし、できた src/research_agent/ui/ だけを Python の段に写す。
# 調査エージェントの図のプラグイン（webui/plugins/research）も同じ段で作り、ui_plugins/ に写す（調査エージェントが配る）
FROM node:22-slim AS webui
WORKDIR /build/webui
COPY webui/package.json webui/package-lock.json ./
RUN npm ci
COPY webui ./
RUN npm run build && npm run build:plugin

FROM python:3.12-slim-bookworm AS base
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /usr/local/bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1

# 依存パッケージだけ先に入れる（コードを変えても、ここはキャッシュが効く）
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src ./src
COPY --from=webui /build/src/research_agent/ui ./src/research_agent/ui
COPY --from=webui /build/src/research_agent/ui_plugins ./src/research_agent/ui_plugins
COPY config ./config
COPY examples ./examples
RUN uv sync --frozen --no-dev
ENV PYTHONPATH=/app

# Hub だけを 1 つで動かす（docs/oss_webui_design.md P3）: 画面・記録・モデルの窓口と、例のエージェント。
#   docker build --target hub -t agent-hub .
#   docker run -p 127.0.0.1:8100:8100 -v agent-hub:/data agent-hub
# モデルは画面の 設定 › モデルを足す で入れる（この PC の Ollama なら http://host.docker.internal:11434/v1）
FROM base AS hub
ENV HUB_HOST=0.0.0.0 HUB_PORT=8100 HUB_DATA=/data HUB_EXAMPLES=1
VOLUME /data
EXPOSE 8100
CMD ["/app/.venv/bin/python", "-m", "research_agent.hub"]

# Research-Agent の各サービス（既定。docker-compose.yml が command で選ぶ）
FROM base AS app
EXPOSE 8000
CMD ["/app/.venv/bin/uvicorn", "--factory", "research_agent.gateway.app:create_app", "--host", "0.0.0.0", "--port", "8000"]

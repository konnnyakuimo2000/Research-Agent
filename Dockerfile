# syntax=docker/dockerfile:1
# ゲートウェイ（画面・記録・OpenAI 互換の入口）と、エージェントのサービスで同じイメージを使う。
# 何を動かすかは docker-compose.yml の command で選ぶ（既定はゲートウェイ）。
# ゲートウェイ・モデルの窓口・画面は Agent Hub（vendor/agent-hub。git submodule。`git submodule update --init` で取る）。
# 画面は Node の段でビルドし（Agent Hub の ui/ → agenthub/ui_dist/）、調査エージェントの図のプラグイン
# （webui/plugins/research）も同じ段で作って ui_plugins/ に写す（調査エージェントが配る）
FROM node:22-slim AS webui
WORKDIR /build
COPY vendor/agent-hub/ui/package.json vendor/agent-hub/ui/package-lock.json vendor/agent-hub/ui/
# npm のキャッシュは BuildKit のキャッシュに置く（作り直しで取り直さない。イメージには入らない）
RUN --mount=type=cache,target=/root/.npm cd vendor/agent-hub/ui && npm ci --no-audit --no-fund
COPY webui/package.json webui/package-lock.json webui/
RUN --mount=type=cache,target=/root/.npm cd webui && npm ci --no-audit --no-fund
COPY vendor/agent-hub/plugin-api vendor/agent-hub/plugin-api
COPY vendor/agent-hub/ui vendor/agent-hub/ui
COPY webui webui
RUN cd vendor/agent-hub/ui && npm run build
RUN cd webui && npm run build:plugin

FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /usr/local/bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1

# 依存パッケージだけ先に入れる（コードを変えても、ここはキャッシュが効く）
COPY pyproject.toml uv.lock README.md ./
COPY vendor/agent-hub/hub/pyproject.toml vendor/agent-hub/hub/
COPY vendor/agent-hub/sdk/python/pyproject.toml vendor/agent-hub/sdk/python/
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project --no-install-local

COPY vendor/agent-hub/hub vendor/agent-hub/hub
COPY vendor/agent-hub/sdk vendor/agent-hub/sdk
COPY --from=webui /build/vendor/agent-hub/hub/src/agenthub/ui_dist ./vendor/agent-hub/hub/src/agenthub/ui_dist
COPY src ./src
COPY --from=webui /build/src/research_agent/ui_plugins ./src/research_agent/ui_plugins
COPY config ./config
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev
ENV PYTHONPATH=/app

EXPOSE 8000
CMD ["/app/.venv/bin/uvicorn", "--factory", "agenthub.gateway.app:create_app", "--host", "0.0.0.0", "--port", "8000"]

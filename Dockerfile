# AnvilGit v3.0.0 — Open-Source GitHub for AI Agents (Multi-Stage Production Container)

# Stage 1: Build React 19 + TypeScript + Vite Frontend Workbench
FROM node:22-alpine AS frontend-builder
WORKDIR /build/frontend
COPY src/frontend/package.json ./
RUN npm install --no-audit --no-fund
COPY src/frontend/ ./
RUN npx tsc --noEmit && npm run build

# Stage 2: Python 3.12 Runtime with Real Git Smart HTTP (git-http-backend) + Git LFS
FROM python:3.12-slim AS runtime

LABEL org.opencontainers.image.title="AnvilGit" \
      org.opencontainers.image.description="Open-Source GitHub for AI Agents — Git Smart HTTP, Git LFS, SSH, Pull Requests, GitHub Actions, GitLab Duo & 100-Tool MCP Hub" \
      org.opencontainers.image.version="3.0.0" \
      org.opencontainers.image.licenses="Apache-2.0" \
      org.opencontainers.image.source="https://github.com/Hoanganhvu123/anvilgit"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    ANVILGIT_ENV=production \
    ANVILGIT_HOST=0.0.0.0 \
    ANVILGIT_PORT=8930 \
    ANVILGIT_GIT_STORAGE_DIR=/var/lib/anvilgit/git_repos \
    ANVILGIT_WORKTREE_BASE_DIR=/var/lib/anvilgit/worktrees \
    ANVILGIT_GIT_HTTP_BACKEND=/usr/lib/git-core/git-http-backend \
    ANVILGIT_GIT_BINARY=git

RUN apt-get update && apt-get install -y --no-install-recommends \
        git \
        curl \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 1000 anvilgit \
    && useradd --uid 1000 --gid anvilgit --shell /bin/bash --create-home anvilgit

WORKDIR /app

COPY pyproject.toml alembic.ini LICENSE README.md ./
COPY src/lfx ./src/lfx
COPY src/sdk ./src/sdk
COPY src/anvilgit-stepflow ./src/anvilgit-stepflow
COPY src/backend/base ./src/backend/base
COPY docs/openapi.json ./docs/openapi.json
COPY --from=frontend-builder /build/frontend/dist ./static

RUN pip install --upgrade pip \
    && pip install --no-cache-dir \
        "psycopg[binary]>=3.2.0" \
        ./src/lfx \
        ./src/sdk \
        ./src/anvilgit-stepflow \
        ./src/backend/base \
    && mkdir -p /var/lib/anvilgit/git_repos /var/lib/anvilgit/worktrees \
    && chown -R anvilgit:anvilgit /app /var/lib/anvilgit

USER anvilgit

EXPOSE 8930

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8930/health || exit 1

CMD ["sh", "-c", "alembic -c /app/alembic.ini upgrade head && exec uvicorn anvilgit_base.main:app --host 0.0.0.0 --port 8930"]

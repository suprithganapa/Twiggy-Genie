# One image: the API, the MCP endpoint and the built web app, on one origin.
FROM node:24-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1 PATH="/srv/backend/.venv/bin:$PATH"
WORKDIR /srv/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev
COPY backend/ ./
# The dataset is not in the repository: use the local copy if there is one, else fetch and verify it.
COPY scripts/get_data.py /srv/scripts/
COPY data/ /srv/data/
RUN python /srv/scripts/get_data.py
COPY evals/ /srv/evals/
COPY --from=web /web/dist /srv/frontend/dist
RUN useradd --system --no-create-home genie
USER genie
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=40s CMD ["python", "-c", "import os,urllib.request as u;u.urlopen(f\"http://127.0.0.1:{os.getenv('PORT','8000')}/api/health\")"]
# One worker: the agent's rate limits are in-process (see ARCHITECTURE.md, trade-offs).
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*' --log-level warning"]

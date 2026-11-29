# syntax=docker/dockerfile:1.7
# The Team Data Center app (Streamlit) in a container. The image holds the code and its Python packages,
# nothing else: no map data, no results, no keys, no solver licences. How to build it, prepare the data,
# run it always on with small limits, switch to full power for a demo and keep it safe: docs/docker.md.

ARG PYTHON_IMAGE=python:3.13-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.11.30

FROM ${UV_IMAGE} AS uv

# ---------------------------------------------------------------- build: the packages of uv.lock
FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
# optional extras of pyproject.toml, space-separated, for example --build-arg EXTRAS=gurobi
ARG EXTRAS=""
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project $(for e in $EXTRAS; do printf -- '--extra %s ' "$e"; done)
COPY . .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev $(for e in $EXTRAS; do printf -- '--extra %s ' "$e"; done)

# ---------------------------------------------------------------- run: code read-only, data in volumes
FROM ${PYTHON_IMAGE}
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /tmp --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=build /app /app
RUN mkdir -p data/cache data/raw out results && chown app:app data/cache data/raw out results
ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    MPLCONFIGDIR=/tmp/matplotlib \
    DCOPT_SOLVER=highs \
    DCOPT_THREADS=2
USER app
EXPOSE 8501
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=4)"]
CMD ["python", "deploy/run_app.py"]

FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 HOST=0.0.0.0 \
    ZYWNOSC_RADAR_DB=/data/prawo.db FASTEMBED_CACHE_PATH=/data/model HF_HOME=/data/hf
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-cache
COPY prawo.py server.py ./
RUN useradd --uid 1000 radar && mkdir /data && chown radar /data
USER radar
VOLUME /data
EXPOSE 8000
CMD ["python", "server.py", "--http"]

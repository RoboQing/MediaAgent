ARG PYTHON_IMAGE=python:3.12-slim
FROM ${PYTHON_IMAGE} AS base
WORKDIR /app
RUN apt-get update \
    && apt-get install -y --no-install-recommends 7zip ffmpeg \
    && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml README.md LICENSE NOTICE ./
COPY src ./src
RUN python -m pip install --no-cache-dir ".[mcp,recognition,web]"
ENV MEDIAAGENT_CONFIG=/config/settings/config.toml \
    PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["mediaagent"]
CMD ["serve"]

FROM base AS runtime
USER 1000:1000

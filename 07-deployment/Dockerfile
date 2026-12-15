# DocsQA service image. Build from the repo root:
#   docker build -f 07-deployment/Dockerfile -t docsqa .
# BASE can point at a mirror when Docker Hub rate-limits pulls (e.g. mirror.gcr.io/library/python:3.12-slim).
ARG BASE=python:3.12-slim
FROM ${BASE}

# PYTHONPATH=/app: import the repo's `common` (which finds data/ next to itself), not the copy pip
# installs into site-packages, which would look for the docs inside site-packages.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PORT=8080 PYTHONPATH=/app
WORKDIR /app

# Dependencies first, so code changes don't invalidate this layer.
COPY pyproject.toml README.md ./
COPY common ./common
# An optional build secret "ca" supplies an extra CA bundle for TLS-intercepting proxies.
# It is used only for this step and never written into the image.
RUN --mount=type=secret,id=ca,required=false \
    if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; pip install ".[serve]"

# Only what the service needs: the docs, Project 3's retrieval code and the service.
COPY data/corpus ./data/corpus
COPY 03-rag ./03-rag
COPY 07-deployment ./07-deployment

# Run as an unprivileged user.
RUN useradd --create-home --uid 10001 app && mkdir -p /app/.runs && chown app /app/.runs
USER app

EXPOSE 8080
# Cloud Run sets $PORT. The API key comes from the environment (a secret), never the image.
CMD ["sh", "-c", "exec uvicorn app:app --app-dir 07-deployment --host 0.0.0.0 --port ${PORT} --workers 1"]

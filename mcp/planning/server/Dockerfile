# NOTE: python 3.10 is pinned because sampo==0.1.2.0.6 declares
# Requires-Python <3.11,>=3.10 and PyPI has no sampo release for 3.11
# (3.10 line) or 3.12+ (2.5.x line, different major). Do not bump to 3.11+
# without also replacing sampo. mcp[cli]==1.23.3 supports 3.10.
FROM python:3.10-slim

ARG MCP_VERSION=1.1.0
LABEL org.opencontainers.image.title="planning-mcp" \
      org.opencontainers.image.version="${MCP_VERSION}"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src:/app/shared_code \
    PORT=8080

WORKDIR /app

RUN apt-get update \
    && apt-get install --no-install-recommends -y libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY planning/server/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY shared_code/mcp_transport ./shared_code/mcp_transport

COPY planning/server/src ./src
COPY planning/VERSION ./VERSION

RUN useradd --uid 10001 --create-home appuser \
    && chown -R 10001:10001 /app
USER 10001

EXPOSE 8080

CMD ["python", "-m", "planning_mcp", "--transport", "streamable-http"]

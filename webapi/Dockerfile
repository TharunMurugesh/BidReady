# BidReady Web API: search, fetch (with headless Chromium for script-driven pages) and monitors.
# Build from the repo root:  docker build -f webapi/Dockerfile -t bidready-webapi .
FROM mcr.microsoft.com/playwright/python:v1.65.3-noble

WORKDIR /srv
COPY webapi/requirements.txt webapi/requirements.txt
RUN pip install --no-cache-dir -r webapi/requirements.txt
COPY webapi webapi

ENV WEBAPI_DB=/data/webapi.sqlite3 \
    WEBAPI_SCHEDULER=on \
    PYTHONUNBUFFERED=1
VOLUME ["/data"]
EXPOSE 8100
USER pwuser
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8100/healthz', timeout=4)"
CMD ["python", "-m", "uvicorn", "webapi.app:app", "--host", "0.0.0.0", "--port", "8100", "--workers", "1", "--proxy-headers"]

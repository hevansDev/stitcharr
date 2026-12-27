# Build from the repository root: docker build -f server/Dockerfile .
FROM python:3.13-slim
WORKDIR /app
COPY server/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 1000 --create-home stitcharr \
    && mkdir /data && chown stitcharr /data
COPY src/floss_matcher floss_matcher
COPY server/stitcharr_server stitcharr_server
COPY LICENSE NOTICE.md ./
USER stitcharr
EXPOSE 8000
HEALTHCHECK --interval=30s --start-period=60s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=5)"
# One worker: the sign-in limit and the one-chart-at-a-time lock live in this process.
CMD ["uvicorn", "--factory", "stitcharr_server.app:create_app", "--host", "0.0.0.0", "--port", "8000"]

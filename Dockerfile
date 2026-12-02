FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/trading \
    AISCALPER_STATE_PATH=/data/trades.enc \
    AISCALPER_LOCK_PATH=/data/aiscalper.lock \
    AISCALPER_HEALTH_PORT=8080 \
    AISCALPER_POLL_SECONDS=120 \
    AISCALPER_CYCLE_TIMEOUT_SECONDS=900

WORKDIR /app

COPY trading/requirements.txt /app/trading/requirements.txt
RUN python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir -r /app/trading/requirements.txt \
    && useradd --system --uid 10001 --create-home trader \
    && mkdir -p /data \
    && chown -R trader:trader /app /data

COPY --chown=trader:trader trading/aiscalper /app/trading/aiscalper

USER trader

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3).read()"

CMD ["python", "-m", "aiscalper.daemon"]

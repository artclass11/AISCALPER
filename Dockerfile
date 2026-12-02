FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/trading \
    AISCALPER_STATE_PATH=/data/trades.enc \
    AISCALPER_LOCK_PATH=/data/aiscalper.lock \
    AISCALPER_HEARTBEAT_PATH=/tmp/aiscalper-heartbeat

WORKDIR /app
COPY trading/requirements.txt /app/trading/requirements.txt
RUN pip install --no-cache-dir -r /app/trading/requirements.txt
COPY trading/aiscalper /app/trading/aiscalper

RUN mkdir -p /data && useradd --system --uid 10001 --create-home trader \
    && chown -R trader:trader /app /data
USER trader

CMD ["python", "-m", "aiscalper.daemon"]

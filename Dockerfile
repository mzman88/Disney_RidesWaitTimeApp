FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py history_db.py index.html ./

RUN mkdir -p /app/data

ENV DATA_DIR=/app/data \
    POLL_INTERVAL_SECONDS=60 \
    COOLDOWN_MINUTES=45 \
    NTFY_SERVER=https://ntfy.sh \
    RECORD_ALL_PARK_RIDES=false

EXPOSE 8000

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]

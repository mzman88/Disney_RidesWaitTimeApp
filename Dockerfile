FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py history_db.py backfill.py index.html ./
COPY static/ ./static/

# Vendor exact pinned Carbon CSS & Charts assets inside the image for offline / park Wi-Fi resilience
ARG CARBON_STYLES_VERSION=1.118.0
ARG CARBON_CHARTS_VERSION=1.27.27
RUN python3 -c "import pathlib, urllib.request; \
    d = pathlib.Path('/app/static/vendor'); d.mkdir(parents=True, exist_ok=True); \
    assets = { \
      'carbon-styles.min.css': 'https://cdn.jsdelivr.net/npm/@carbon/styles@${CARBON_STYLES_VERSION}/css/styles.min.css', \
      'carbon-charts.min.css': 'https://cdn.jsdelivr.net/npm/@carbon/charts@${CARBON_CHARTS_VERSION}/dist/styles.min.css', \
      'carbon-charts.umd.js': 'https://cdn.jsdelivr.net/npm/@carbon/charts@${CARBON_CHARTS_VERSION}/dist/umd/bundle.umd.js', \
    }; \
    [urllib.request.urlretrieve(url, d / name) for name, url in assets.items()]"

RUN mkdir -p /app/data

ENV DATA_DIR=/app/data \
    POLL_INTERVAL_SECONDS=60 \
    COOLDOWN_MINUTES=45 \
    NTFY_SERVER=https://ntfy.sh \
    RECORD_ALL_PARK_RIDES=false

EXPOSE 8000

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]

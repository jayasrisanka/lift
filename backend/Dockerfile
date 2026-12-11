FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LIFT_DATA_DIR=/data
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

RUN useradd --create-home lift && mkdir -p /data && chown lift /data
USER lift
VOLUME /data
EXPOSE 8200
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8200/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8200"]

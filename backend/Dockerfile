# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DATABASE_URL=sqlite:////app/data/preqa.db \
    CLASSIFIER_MODEL_DIR=/app/models/nli-deberta-v3-base

# Tesseract reads scanned documents and photo date stamps (app/documents.py).
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/__init__.py app/classifier.py app/download_model.py ./app/
# The text classifier's model (pinned revision and checksums, ~250 MB), in its own layer so code
# changes don't download it again.
RUN python -m app.download_model /app/models/nli-deberta-v3-base

COPY app ./app
# Fail the build on a malformed rule file rather than at start-up.
RUN python -c "from app.rules import load_rules; print(len(load_rules()), 'rules')"

RUN useradd --system --uid 1001 api && mkdir -p /app/data && chown -R api /app/data
USER api
EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=3s --retries=20 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/up')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

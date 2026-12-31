FROM python:3.13-slim
# postgresql-client: create_db.sh and backups; tesseract-ocr: reading scanned bills; fonts-liberation: the rupee sign in PDFs
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client tesseract-ocr fonts-liberation \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Run as an ordinary user, not root.
RUN useradd --uid 10001 --no-create-home --home-dir /app app && mkdir -p /data/uploads && chown app:app /data/uploads
USER app

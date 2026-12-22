FROM python:3.13-slim
# postgresql-client: create_db.sh and backups; tesseract-ocr: reading scanned bills
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

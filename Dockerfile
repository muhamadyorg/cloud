FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libmagic1 \
    libpq-dev \
    gcc \
    && rm -rf /var/lib/apt/lists/*

COPY cloudvault/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY cloudvault/ ./cloudvault/

WORKDIR /app/cloudvault

ENV PYTHONUNBUFFERED=1
ENV UPLOAD_DIR=/data/uploads

VOLUME ["/data"]

EXPOSE 8080

CMD ["python", "main.py", "--host", "0.0.0.0", "--port", "8080"]

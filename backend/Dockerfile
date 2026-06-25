FROM python:3.11-slim

# Pillow needs a few system libs; keep the image lean.
RUN apt-get update && apt-get install -y --no-install-recommends \
    libjpeg62-turbo \
    zlib1g \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

# Bind to 0.0.0.0 inside the container so it is reachable from the host.
ENV MS_HOST=0.0.0.0
CMD ["python", "main.py"]

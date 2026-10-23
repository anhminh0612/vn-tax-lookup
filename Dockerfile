FROM python:3.12-slim

# Install system dependencies for Pillow and OpenCV (if using ddddocr)
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    libgl1 \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN pip install --no-cache-dir -e .[web]

EXPOSE 8000

CMD ["python", "-m", "vn_tax_lookup", "serve", "--host", "0.0.0.0", "--port", "8000"]

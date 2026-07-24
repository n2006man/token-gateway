# 1. Use a lightweight Python base image
FROM python:3.11-slim

# 2. Set environment variables to optimize Python runtime
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8000

# 3. Set the working directory inside the container
WORKDIR /app

# 4. Install system dependencies required for C++ builds/models
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

# 5. Copy and install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 6. PRE-BAKE MODELS: Download embedding models during build time to eliminate cold starts!
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5')"

# 7. Copy application code into the container
COPY . .

# 8. Expose the API port
EXPOSE 8000

# 9. Start the production server with 4 worker threads for maximum throughput
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4"]

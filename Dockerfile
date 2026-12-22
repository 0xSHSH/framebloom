# -------------------------------------------------------
# Framebloom — Python application image (Phase 2)
# -------------------------------------------------------
FROM python:3.11-slim-bookworm
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

# System-level deps:
#   ffmpeg     — video encoding (MoviePy, HTML->MP4 conversion)
#   build-essential — C extensions (some Python packages)
#   curl       — healthcheck
#   libgl1     — OpenCV headless support
#   git        — some pip packages fetch via git
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl \
        build-essential \
        ffmpeg \
        fonts-dejavu-core \
        libgl1 \
        libglib2.0-0 \
        git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies (cached layer)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Install Playwright + Chromium browser
RUN pip install --no-cache-dir playwright \
    && playwright install chromium \
    && playwright install-deps chromium

# Copy application source
COPY app/           ./app/
COPY orchestration/ ./orchestration/
COPY celery_tasks.py .

# Render output directory
RUN mkdir -p /data /tmp/framebloom render_outputs

# Non-root user for security
RUN useradd -u 1000 --create-home --shell /bin/bash appuser \
    && chown -R appuser:appuser /data /app render_outputs /tmp/framebloom
USER appuser

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]

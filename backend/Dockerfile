# TeamPulse Backend Production Dockerfile (Python 3.12)
FROM python:3.12-slim

# Prevent .pyc creation, enable unbuffered stdout/stderr logs, and disable pip cache/version check
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Install minimal runtime OS packages:
# - ca-certificates for TLS calls to AWS DynamoDB and Google Gemini endpoints
# - tzdata for Python zoneinfo.ZoneInfo timezone resolution in ADK chat sessions
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/*

# Align WORKDIR with REPO_ROOT (Path(__file__).parents[3] -> /app) so default
# paths like backend/data/teampulse_adk_sessions.db resolve cleanly inside /app/backend/data
WORKDIR /app/backend

# Create unprivileged user and writable data directory for Google ADK session storage
RUN groupadd --system teampulse \
    && useradd --system --gid teampulse --create-home --home-dir /home/teampulse teampulse \
    && mkdir -p /app/backend/data \
    && chown -R teampulse:teampulse /app/backend

# Install pinned Python dependencies first to maximize Docker build layer caching
COPY --chown=teampulse:teampulse requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy backend application source (excluding secrets, venv, tests, and local DBs via .dockerignore)
COPY --chown=teampulse:teampulse app/ ./app/
COPY --chown=teampulse:teampulse pyproject.toml ./

USER teampulse

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

# Run FastAPI via Uvicorn bound to all container interfaces without development reload
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

# ==========================================
# Stage 1: Dependency Builder (Python 3.12)
# ==========================================
FROM python:3.12-slim AS builder

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

# Create isolated virtual environment and upgrade pip in builder only
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir --upgrade pip>=26.2

COPY requirements.prod.txt ./
RUN /opt/venv/bin/pip install --no-cache-dir -r requirements.prod.txt \
    && /opt/venv/bin/pip check \
    && /opt/venv/bin/pip uninstall -y pip setuptools wheel || true

# Prune unneeded Python bytecode/test directories inside site-packages while keeping package metadata
RUN find /opt/venv -depth -type d \( -name '__pycache__' -o -name 'tests' -o -name 'test' \) -exec rm -rf '{}' + 2>/dev/null || true

# ==========================================
# Stage 2: Hardened Production Runtime
# ==========================================
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

# Apply Debian security updates (openssl, glibc, shadow, libzstd, etc.) and remove base pip to shrink attack surface
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends ca-certificates tzdata \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/* /usr/local/lib/python3.12/ensurepip /usr/local/lib/python3.12/site-packages/pip* /usr/local/bin/pip*

WORKDIR /app/backend

RUN groupadd --system teampulse \
    && useradd --system --gid teampulse --create-home --home-dir /home/teampulse teampulse \
    && mkdir -p /app/backend/data \
    && chown -R teampulse:teampulse /app/backend

COPY --from=builder /opt/venv /opt/venv
COPY --chown=teampulse:teampulse app/ ./app/
COPY --chown=teampulse:teampulse pyproject.toml ./

USER teampulse

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

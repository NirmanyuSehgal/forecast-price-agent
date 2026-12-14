FROM python:3.13-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# ---------------------------------------------------------------------------
# Stage 1: install dependencies (cached layer)
# ---------------------------------------------------------------------------
FROM base AS deps

COPY pyproject.toml ./
RUN pip install --upgrade pip && \
    pip install --no-cache-dir . 2>/dev/null

# ---------------------------------------------------------------------------
# Stage 2: production image
# ---------------------------------------------------------------------------
FROM base AS production

# Runtime system libs required by compiled ML deps (lightgbm -> libgomp).
# Kept here (not in base) so the deps stage's pip-install layer stays cached.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=deps /usr/local/lib/python3.13/site-packages /usr/local/lib/python3.13/site-packages
COPY --from=deps /usr/local/bin /usr/local/bin

COPY src ./src
COPY config ./config
COPY entrypoint.sh /entrypoint.sh

# Unprivileged runtime user; entrypoint drops privileges after fixing any
# root-owned named-volume mount.
RUN groupadd --system fpa \
    && useradd --system --gid fpa --home /app fpa \
    && chmod +x /entrypoint.sh \
    && mkdir -p data/runs data/checkpoints \
    && chown -R fpa:fpa /app/data

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/health').status==200 else 1)"

ENTRYPOINT ["/entrypoint.sh"]
CMD ["python", "-m", "src"]

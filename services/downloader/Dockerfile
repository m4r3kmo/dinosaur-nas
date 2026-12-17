# ==========================================
# Stage 1: React frontend build
# ==========================================

FROM docker.io/library/node:26-bookworm-slim AS frontend

WORKDIR /build

COPY frontend/package.json frontend/package-lock.json ./

RUN npm ci

COPY frontend/index.html ./
COPY frontend/tsconfig.json ./
COPY frontend/vite.config.ts ./
COPY frontend/src/ ./src/

RUN npm run build


# ==========================================
# Stage 2: Python production runtime
# ==========================================

FROM docker.io/library/python:3.13-slim-bookworm

LABEL org.opencontainers.image.title="Dinosaur Downloader"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    TZ=Europe/Bratislava \
    DOWNLOADER_STATE_DIR=/state \
    DOWNLOADER_STATIC_DIR=/app/frontend \
    NAS_MOUNT_PATH=/mnt/storage/media

WORKDIR /app/backend

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        openssl \
        tzdata \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --gid 1000 downloader \
    && useradd --uid 1000 \
        --gid 1000 \
        --create-home \
        downloader

COPY backend/requirements.txt ./

RUN pip install --no-cache-dir -r requirements.txt

COPY backend/main.py ./
COPY backend/auth.py ./
COPY backend/discover/ ./discover/
COPY backend/providers/ ./providers/
COPY backend/system_metrics.py ./
COPY backend/fastshare.py ./
COPY backend/download.py ./
COPY backend/download_queue.py ./
COPY backend/jellyfin.py ./
COPY backend/media_import.py ./
COPY backend/storage_config.py ./

COPY --from=frontend /build/dist /app/frontend

RUN mkdir -p /state /mnt/storage/media \
    && chown -R 1000:1000 /app /state

ARG DOWNLOADER_VERSION
RUN printf '%s\n' "${DOWNLOADER_VERSION}" > /app/VERSION
LABEL org.opencontainers.image.version="${DOWNLOADER_VERSION}"
ENV DOWNLOADER_VERSION="${DOWNLOADER_VERSION}"

USER 1000:1000

EXPOSE 8085

CMD ["python", "-m", "uvicorn", "main:app", \
     "--host", "0.0.0.0", \
     "--port", "8085", \
     "--workers", "1"]

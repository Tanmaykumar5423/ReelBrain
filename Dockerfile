FROM python:3.11-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PYTHONIOENCODING=utf-8 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app/src \
    HOME=/home/reelbrain \
    XDG_CACHE_HOME=/home/reelbrain/.cache \
    OMP_NUM_THREADS=2 \
    OPENBLAS_NUM_THREADS=1 \
    TOKENIZERS_PARALLELISM=false

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates ffmpeg libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin reelbrain

WORKDIR /app

COPY pyproject.toml README.md ./
COPY config.yaml ./config.yaml
COPY src ./src
COPY scripts ./scripts

RUN python -m pip install --upgrade pip \
    && python -m pip install ".[local]" \
    && mkdir -p /app/data /imports /home/reelbrain/.cache \
    && chown -R reelbrain:reelbrain /app/data /imports /home/reelbrain

USER reelbrain

ENTRYPOINT ["python", "-m", "reelbrain"]
CMD ["run"]

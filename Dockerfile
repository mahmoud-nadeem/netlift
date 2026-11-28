# NetLift API image (T59). One image serves the FastAPI service and, after #127, the
# Streamlit dashboard (docker-compose.yml chooses the command).
#
# The champion model is not baked in: artifacts/champion/ is git-ignored and shared as
# a zip with its SHA-256 (scripts/export_champion.py). docker-compose.yml mounts it
# read-only at /app/champion and sets NETLIFT_MODEL_DIR when NETLIFT_CHAMPION is set.
# Without NETLIFT_MODEL_DIR the API serves the T45 mock.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MLFLOW_DISABLE_AGENT_HINT=1

# LightGBM needs the OpenMP runtime.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dependencies first, so a code change does not reinstall them.
COPY requirements.txt ./
RUN pip install -r requirements.txt

# Editable install keeps src/ and config/ side by side, as in development, so code
# that reads config/ by its path relative to src/ finds it.
COPY pyproject.toml README.md ./
COPY src ./src
COPY config ./config
RUN pip install --no-deps -e .

# The dashboard's code, once #127 has merged; harmless while the folder is absent.
COPY . /tmp/context
RUN if [ -d /tmp/context/dashboard ]; then cp -r /tmp/context/dashboard ./dashboard; fi \
    && rm -rf /tmp/context

RUN useradd --create-home netlift
USER netlift

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"

CMD ["uvicorn", "netlift.api.app:app", "--host", "0.0.0.0", "--port", "8000"]

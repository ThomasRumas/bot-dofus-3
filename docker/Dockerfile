# Data-prep image for bot-dofus-3.
#
# Builds everything needed to turn a local Dofus 3 client install into the resource
# database: the .NET client extractor, the dofus-maps cache fetcher, and the Python
# correlation/mapping scripts. All results are written to the mounted DATA_DIR volume —
# nothing is stored in the image. The bot itself still runs locally with uv.
#
# Build:  docker build -t bot-dofus-data -f docker/Dockerfile .
# Run:    docker run --rm -v <dofus-folder>:/dofus:ro -v <data-dir>:/data bot-dofus-data
FROM mcr.microsoft.com/dotnet/sdk:8.0

# --- Python toolchain (uv manages the 3.14 interpreter + venv) ---
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN curl -LsSf https://astral.sh/uv/install.sh | sh
ENV PATH="/root/.local/bin:${PATH}"
RUN uv python install 3.14

WORKDIR /app

# Python dependencies + the bot package, installed into .venv at build time.
# The repo-root README.md is required by the uv_build backend
# (backend/pyproject.toml references it as ../README.md).
COPY backend/pyproject.toml backend/uv.lock ./
COPY README.md /README.md
COPY backend/src ./src
RUN uv sync --no-dev

# --- .NET tool: pre-build the client extractor so the job never recompiles ---
COPY backend/tools/map-extractor ./tools/map-extractor
RUN dotnet publish tools/map-extractor -c Release -o /opt/map-extractor

# Pipeline scripts + entrypoint
COPY backend/scripts ./scripts
COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

ENTRYPOINT ["/entrypoint.sh"]
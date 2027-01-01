ARG PYTHON_VERSION=3.12-slim

FROM python:${PYTHON_VERSION} AS base

FROM base AS builder
# --- Install Poetry ---
ARG POETRY_VERSION=2.0.0

ENV POETRY_HOME=/opt/poetry
ENV POETRY_NO_INTERACTION=1
ENV POETRY_VIRTUALENVS_IN_PROJECT=1
ENV POETRY_VIRTUALENVS_CREATE=1
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
# Tell Poetry where to place its cache and virtual environment
ENV POETRY_CACHE_DIR=/opt/.cache

RUN pip install "poetry==${POETRY_VERSION}"

WORKDIR /app

# --- Reproduce the environment ---
# You can comment the following two lines if you prefer to manually install
#   the dependencies from inside the container.
COPY pyproject.toml poetry.lock  ./
RUN cat ./pyproject.toml

# Install the dependencies and clear the cache afterwards.
#   This may save some MBs.
RUN poetry install --no-root --without=dev && rm -rf $POETRY_CACHE_DIR

# The yearly slideshow is made by marp, which is a node program
FROM node:22-slim AS marp
RUN npm install --global @marp-team/marp-cli@4.5.2

# Now let's build the runtime image from the builder.
#   We'll just copy the env and the PATH reference.
FROM base AS runtime

# The browser marp makes the pdf with, and what it takes to show an emoji
RUN apt-get update \
  && apt-get install -y --no-install-recommends \
    chromium fonts-dejavu-core fonts-noto-color-emoji \
  && rm -rf /var/lib/apt/lists/*
COPY --from=marp /usr/local/bin/node /usr/local/bin/node
COPY --from=marp /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/@marp-team/marp-cli/marp-cli.js \
    /usr/local/bin/marp \
  && marp --version
ENV CHROME_PATH=/usr/bin/chromium

WORKDIR /usr/src/app
COPY leistungsbot ./leistungsbot
RUN cat ./leistungsbot/_version.py

ENV VIRTUAL_ENV=/app/.venv
ENV PATH="/app/.venv/bin:$PATH"

COPY --from=builder ${VIRTUAL_ENV} ${VIRTUAL_ENV}

ENV LEISTUNGSBOT_CONFIG_FILE="/config/BotConfig.yml"
# the database is a file now, keep it on a volume
ENV LEISTUNGSBOT_SQLITE__PATH="/data/leistungs_db.sqlite"
VOLUME /data
# only used once there is a webapp_url. What reaches it from outside of the
# container is up to whoever publishes the port.
ENV LEISTUNGSBOT_WEB_HOST="0.0.0.0"
EXPOSE 8080

# see leistungsbot/health.py, which also restarts a bot that hangs
HEALTHCHECK --interval=1m --timeout=10s --start-period=2m \
  CMD [ "python", "-m", "leistungsbot.health" ]

CMD [ "python", "-m", "leistungsbot" ]

FROM ghcr.io/astral-sh/uv:0.13.13-python3.13-trixie-slim@sha256:9e39bc6371dd6bbbff46f98f7228ad4aa0ba50a4082055908b4344f205c49e00
ENV UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SPARK_CONF_DIR=/app/spark/conf \
    REPORTS_DIR=/app/reports

WORKDIR /app

# hadolint ignore=DL3008
RUN <<EOF
set -e
apt-get update -y
apt-get install -y --no-install-recommends openjdk-21-jre-headless
rm -rf /var/lib/apt/lists/*
apt-get purge -y --auto-remove -o APT::AutoRemove::RecommendsImportant=false

groupadd -r -g 65532 nonroot
useradd --create-home --shell /bin/bash --uid 65532 -g nonroot nonroot

uv venv /app/.venv
EOF

# Install dependencies
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=requirements.txt,target=requirements.txt \
    uv pip install --no-cache-dir -r requirements.txt

# Copy the project into the image
COPY --chown=65532:65532 . /app

# writable without a mounted folder, e.g. in Argo Workflows
RUN install -d -o 65532 -g 65532 /app/reports

ENV PATH="/app/.venv/bin:$PATH"

USER 65532:65532

RUN SPARK_INSTALL_PACKAGES_AND_EXIT=1 python3 /app/check_dq.py

ENTRYPOINT [ "python3", "/app/check_dq.py" ]

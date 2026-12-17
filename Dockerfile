FROM python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
RUN --mount=type=bind,source=deploy/bookworm-security.sh,target=/tmp/bookworm-security.sh \
    DEBIAN_FRONTEND=noninteractive sh /tmp/bookworm-security.sh
WORKDIR /app
COPY requirements-runtime.txt .
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements-runtime.txt
COPY app ./app
COPY alembic.ini ./
COPY migrations ./migrations
RUN useradd --uid 10001 --no-create-home --no-log-init bot
USER bot
CMD ["python", "-m", "app.main"]

FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY alembic.ini ./
COPY migrations ./migrations
# COPY preserves restrictive checkout modes (for example umask 077).
# Normalize only runtime source/config, never host secrets or the whole image.
RUN chmod 0555 /app \
    && find /app/app /app/migrations -type d -exec chmod 0555 {} + \
    && find /app/app /app/migrations -type f \( -name '*.py' -o -name '*.mako' \) -exec chmod 0444 {} + \
    && chmod 0444 /app/alembic.ini \
    && useradd --create-home bot
USER bot
CMD ["python", "-m", "app.main"]

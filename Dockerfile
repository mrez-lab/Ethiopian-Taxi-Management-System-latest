FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DJANGO_SETTINGS_MODULE=config.settings

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
        libpq5 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system ettms \
    && useradd --system --gid ettms --home-dir /app --shell /sbin/nologin ettms

COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

COPY --chown=ettms:ettms . .

RUN mkdir -p /app/staticfiles /app/media \
    && chown -R ettms:ettms /app/staticfiles /app/media

USER ettms

# Build-time collectstatic using safe dummy env values (no real secrets baked into image)
RUN DJANGO_SECRET_KEY=build-only-placeholder-key-not-used-at-runtime-0123456789 \
    DJANGO_DEBUG=False \
    DJANGO_ALLOWED_HOSTS=localhost \
    python manage.py collectstatic --noinput

EXPOSE 8000

CMD ["daphne", "-b", "0.0.0.0", "-p", "8000", "config.asgi:application"]

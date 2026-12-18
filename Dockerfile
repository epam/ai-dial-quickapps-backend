FROM python:3.13-alpine AS builder

RUN apk update && apk upgrade --no-cache libcrypto3 libssl3 zlib musl musl-utils
RUN apk add --no-cache gcc alpine-sdk linux-headers musl-dev git
RUN pip install --no-cache-dir poetry==2.3.2

WORKDIR /app

COPY pyproject.toml poetry.lock poetry.toml README.md ./
RUN poetry install --no-interaction --no-ansi --no-cache --no-root \
  --no-directory --only main

COPY  ./src/quickapp /app/quickapp
COPY  ./config/predefined /app/predefined
RUN poetry install --no-interaction --no-ansi --no-cache --only main

FROM python:3.13-alpine AS runtime

RUN apk update && apk upgrade --no-cache libcrypto3 libssl3 libexpat zlib musl musl-utils libuuid busybox busybox-binsh ssl_client sqlite-libs && \
    apk add --no-cache ca-certificates mailcap

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYDANTIC_V2=True

# Copy the sources and virtual env. No poetry.
RUN adduser -u 1001 --disabled-password --gecos "" appuser
COPY --chown=appuser --from=builder /app .

# pip vendors vulnerable msgpack/setuptools; not needed at runtime
RUN rm -rf \
      /usr/local/lib/python*/site-packages/pip \
      /usr/local/lib/python*/site-packages/pip-*.dist-info \
      /usr/local/lib/python*/ensurepip \
      /usr/local/bin/pip \
      /usr/local/bin/pip3 \
      /usr/local/bin/pip3.* \
      .venv/lib/python*/site-packages/pip \
      .venv/lib/python*/site-packages/pip-*.dist-info \
      .venv/bin/pip \
      .venv/bin/pip3 \
      .venv/bin/pip3.*

COPY docker_cacert_entrypoint.sh /docker_cacert_entrypoint.sh
RUN echo '#!/bin/sh' > /docker_entrypoint.sh && \
    echo 'set -e' >> /docker_entrypoint.sh && \
    echo '. /docker_cacert_entrypoint.sh' >> /docker_entrypoint.sh && \
    echo '. ./.venv/bin/activate' >> /docker_entrypoint.sh && \
    echo 'exec "$@"' >> /docker_entrypoint.sh && \
    chmod +x /docker_entrypoint.sh /docker_cacert_entrypoint.sh

EXPOSE 5000

# Keep idle connections open longer than DIAL Core's upstream client.idleTimeout (300 s by default),
# so Core closes them first and never reuses a socket the server already closed (502 "No route").
# uvicorn's CLI reads UVICORN_* variables; a deployment can override this with pod env.
ENV UVICORN_TIMEOUT_KEEP_ALIVE=310

USER appuser
ENTRYPOINT ["/docker_entrypoint.sh"]

# 127.0.0.1, not localhost: localhost resolves to ::1 and uvicorn listens on IPv4 only.
HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=6 \
  CMD wget --no-verbose --tries=1 --spider http://127.0.0.1:5000/health || exit 1

CMD ["uvicorn", "quickapp.app:app", "--host", "0.0.0.0", "--port", "5000", "--lifespan", "on"]

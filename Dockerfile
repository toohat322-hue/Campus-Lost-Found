# Container image for the Campus Lost & Found app.
# Small official Python image, pinned to an exact version so every build is the same.
FROM python:3.12.16-slim-trixie

# Don't write .pyc files; print logs immediately (no buffering) so Docker/Loki see them at once.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Layer caching: copy ONLY requirements.txt first and install it. Docker reuses this
# layer on the next build as long as requirements.txt does not change, so editing
# the code does not reinstall all packages.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Now copy the application code (changes often → its own, later layer).
COPY app/ ./app/

# Security: run as a normal user, not root. /data holds the SQLite file
# (a Docker volume is mounted there) and must be writable by that user.
RUN useradd --create-home appuser \
    && mkdir -p /data \
    && chown appuser:appuser /data
USER appuser

# Version shown by /health. The CI pipeline passes the git commit id (--build-arg APP_VERSION=...).
ARG APP_VERSION=1.0.0
ENV APP_VERSION=${APP_VERSION} \
    DB_PATH=/data/lostfound.db
EXPOSE 5000

# Docker calls /health every 15 s; 3 failures in a row → container is "unhealthy".
# The slim image has no curl, so we use Python's standard library instead.
HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:5000/health', timeout=3)"

# gunicorn = production web server.
#   --workers 1 --threads 4 : ONE process (prometheus_client counters live inside a process,
#                             several processes would each report different numbers),
#                             4 threads to serve requests in parallel.
#   --log-level warning     : hide gunicorn's own plain-text info lines; our app writes
#                             JSON logs. (gunicorn's access log is off by default.)
CMD ["gunicorn", "--workers", "1", "--threads", "4", "--bind", "0.0.0.0:5000", \
     "--log-level", "warning", "app:create_app()"]

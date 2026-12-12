# Image for the Silent Signals API. Not built or tested in this phase.

# Python version used for the image. The default is 3.12. The test suite passed
# on Python 3.12 (3.12.10) and on 3.11 when verified locally in a throwaway
# environment. 3.11 stays selectable with --build-arg PYTHON_VERSION=3.11.
# (This ARG is only used in FROM, so it does not need to be redeclared.)
ARG PYTHON_VERSION=3.12
FROM python:${PYTHON_VERSION}-slim

# Do not write .pyc files, and print logs immediately instead of buffering.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

WORKDIR /srv

# Copy requirements first so Docker can reuse the installed layer when only
# the application code changes.
# pandas is not installed: the dataset scripts in app/ are offline tooling
# and are never imported at runtime.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ app/

# Run as a non-root user.
RUN useradd --system --no-create-home appuser
USER appuser

# No SILENT_SIGNALS_* variables or secrets are set in this image.
# Pass settings at run time, for example: docker run -e SILENT_SIGNALS_TIMEOUT_SECONDS=10 ...
EXPOSE 8000

# The health check only calls the local /health endpoint, which makes no
# request to the upstream weather service.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

# No --reload: that option is for development only.
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]

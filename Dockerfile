# Multi-stage build for minimal final image
FROM python:3.10-slim AS builder

# Set working directory
WORKDIR /app

# Install Poetry
ENV POETRY_VERSION=1.8.2 \
    POETRY_HOME=/opt/poetry \
    POETRY_NO_INTERACTION=1 \
    POETRY_VIRTUALENVS_IN_PROJECT=1 \
    POETRY_VIRTUALENVS_CREATE=1 \
    POETRY_CACHE_DIR=/tmp/poetry_cache

RUN pip install --no-cache-dir poetry==${POETRY_VERSION}

# Copy dependency files
COPY pyproject.toml ./

# Install dependencies (without dev dependencies)
RUN poetry install --without dev --no-root && rm -rf $POETRY_CACHE_DIR

# Final stage - runtime image
FROM python:3.10-slim AS runtime

# Create non-root user for security
RUN groupadd -r metar && useradd -r -g metar metar

# Set working directory
WORKDIR /app

# Copy virtual environment from builder
COPY --from=builder /app/.venv /app/.venv

# Copy application code
COPY server.py ./

# Set ownership to non-root user
RUN chown -R metar:metar /app

# Switch to non-root user
USER metar

# Create cache directory
RUN mkdir -p /home/metar/.cache

# Set environment variables
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD python -c "import sys; sys.exit(0)"

# Run the server
CMD ["python", "server.py"]

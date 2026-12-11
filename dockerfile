# Use Alpine Linux for minimal attack surface
FROM python:3.11-alpine

# Install only essential system packages
RUN apk add --no-cache --virtual .build-deps \
    gcc \
    musl-dev \
    && apk add --no-cache \
    tini \
    && rm -rf /var/cache/apk/*

# Set working directory
WORKDIR /app

# Copy requirements first (for better caching)
COPY requirements.txt .

# Install Python dependencies with minimal footprint
RUN pip install --no-cache-dir -r requirements.txt \
    && find /usr/local/lib/python3.11 -name "*.pyc" -delete \
    && find /usr/local/lib/python3.11 -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true

# Copy application code
COPY . .

# Create non-root user
RUN adduser -D -u 1000 redisuser \
    && chown -R redisuser:redisuser /app

# Switch to non-root user
USER redisuser

# Listen on all interfaces inside the container, so the published port
# reaches the server (127.0.0.1 would only accept connections from inside)
ENV MYREDIS_HOST=0.0.0.0

# Expose port
EXPOSE 6380

# Use tini as entrypoint for proper signal handling
ENTRYPOINT ["/sbin/tini", "--"]

# Run the server
CMD ["python", "-m", "src.main"]
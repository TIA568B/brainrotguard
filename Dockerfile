FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Run as a fixed non-root user (UID 999). The image's /app/db is owned by it, so a
# named volume inherits the right owner. For a host bind mount, run once:
#   chown -R 999:999 <host-dir>
RUN useradd -r -u 999 -m -s /bin/false appuser && mkdir -p /app/db && chown -R appuser:appuser /app
USER 999:999

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/static/favicon-32.png', timeout=4)" || exit 1

CMD ["sh", "-c", "if [ -f /app/config.yaml ]; then exec python main.py -c /app/config.yaml; else exec python main.py; fi"]

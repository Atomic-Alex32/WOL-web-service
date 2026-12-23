FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends iproute2 iputils-ping \
    && cp /usr/bin/ping /usr/bin/ping-plain && mv /usr/bin/ping-plain /usr/bin/ping \
    && rm -rf /var/lib/apt/lists/* && mkdir /data && touch /data/.keep && chown -R 10001:10001 /data
WORKDIR /app
COPY app.py .
COPY static static
ENV DATABASE=/data/devices.db PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
 CMD python -c "import os,urllib.request as u; u.urlopen('http://'+(os.environ.get('BIND') if os.environ.get('BIND') not in (None,'0.0.0.0') else '127.0.0.1')+':'+os.getenv('HTTP_PORT','8080')+'/health',timeout=3)"
CMD ["python","app.py"]

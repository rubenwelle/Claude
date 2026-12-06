# Werkt op x86-pc's en op Raspberry Pi (arm64).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TS_DATA_DIR=/data \
    TS_PORT=8002

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

RUN useradd --system --uid 1000 --home /app thuisstroom \
    && mkdir -p /data && chown thuisstroom /data
# Voor een P1-USB-kabel moet de gebruiker bij de groep 'dialout' horen.
RUN usermod -aG dialout thuisstroom
USER thuisstroom

VOLUME ["/data"]
EXPOSE 8002
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD python -c "import os,sys,urllib.request; url='http://127.0.0.1:%s/api/health' % os.environ.get('TS_PORT', '8002'); sys.exit(0 if urllib.request.urlopen(url, timeout=4).status == 200 else 1)"

CMD ["python", "-m", "app.main"]

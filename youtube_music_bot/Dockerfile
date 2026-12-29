FROM brainicism/bgutil-ytdlp-pot-provider:2.0.2-deno AS pot-provider

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1
WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg curl ca-certificates unzip \
    && rm -rf /var/lib/apt/lists/*

COPY --from=pot-provider /app /opt/bgutil-provider

RUN curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir -U --pre "yt-dlp[default]" \
    && pip install --no-cache-dir -U bgutil-ytdlp-pot-provider

COPY . .

RUN python -m yt_dlp --version \
    && deno --version

CMD ["python", "main.py"]

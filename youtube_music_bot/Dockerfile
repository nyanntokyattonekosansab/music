
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1
WORKDIR /app

# --------------------------------------------------
# システムパッケージ
# --------------------------------------------------

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg \
        curl \
        ca-certificates \
        git \
        unzip \
    && rm -rf /var/lib/apt/lists/*

# --------------------------------------------------
# Deno
# --------------------------------------------------

RUN curl -fsSL https://deno.land/install.sh \
    | DENO_INSTALL=/usr/local sh

ENV PATH="/usr/local/bin:${PATH}"

# --------------------------------------------------
# bgutil PO Token Provider
# --------------------------------------------------

RUN git clone \
    --depth 1 \
    --branch 2.0.2 \
    https://github.com/Brainicism/bgutil-ytdlp-pot-provider.git \
    /root/bgutil-ytdlp-pot-provider \
    && cd /root/bgutil-ytdlp-pot-provider/server \
    && deno install --allow-scripts=npm:canvas --frozen

# --------------------------------------------------
# Pythonライブラリ
# --------------------------------------------------

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir -U --pre "yt-dlp[default]" \
    && pip install --no-cache-dir --force-reinstall "bgutil-ytdlp-pot-provider==2.0.2"

# --------------------------------------------------
# アプリケーション
# --------------------------------------------------

COPY . .

# --------------------------------------------------
# 起動前確認
# --------------------------------------------------

RUN python -m yt_dlp --version \
    && deno --version

CMD ["python", "main.py"]

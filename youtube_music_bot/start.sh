#!/bin/sh
set -e

cd /app/bgutil-ytdlp-pot-provider/server

deno install --allow-scripts=npm:canvas --frozen

deno run \
    --allow-env \
    --allow-net \
    --allow-ffi=. \
    --allow-read=. \
    src/main.ts \
    --host 127.0.0.1 \
    --port 4416 &

POT_PID=$!

cd /app

python main.py &
BOT_PID=$!

wait $BOT_PID

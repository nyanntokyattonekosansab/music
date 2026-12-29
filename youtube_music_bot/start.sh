#!/bin/sh

set -e

cd /app/bgutil-ytdlp-pot-provider/server

deno install --allow-scripts=npm:canvas --frozen

deno task start &
POT_PID=$!

cd /app

python main.py &
BOT_PID=$!

wait $BOT_PID

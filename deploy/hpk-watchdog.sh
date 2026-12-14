#!/bin/sh
# Cron jede Minute: haelt uvicorn (127.0.0.1:8431) am Leben, migriert vor dem Start. Stop: kill $(cat ~/.tmp/hpk.pid)
D=/usr/home/agcy4y/hpk/backend; PID=/usr/home/agcy4y/.tmp/hpk.pid; LOG=/usr/home/agcy4y/www_logs/hpk.pcmdwp.at/app.log
[ -f "$D/.env" ] || exit 0
[ -f "$PID" ] && kill -0 "$(cat "$PID")" 2>/dev/null && exit 0
cd "$D" && set -a && . ./.env && set +a || exit 1
.venv/bin/alembic upgrade head >> "$LOG" 2>&1 || exit 1
nohup .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8431 --proxy-headers --forwarded-allow-ips 127.0.0.1 >> "$LOG" 2>&1 &
echo $! > "$PID"

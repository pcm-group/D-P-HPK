#!/usr/bin/env bash
# usage: SSHPASS=... deploy/deploy.sh   (or ssh key; password only via env, never in git). Server .env is never touched.
set -euo pipefail; cd "$(dirname "$0")/.."
S="${SSHPASS:+sshpass -e }"; H=agcy4y@www699.your-server.de; SSH="${S}ssh -p222"
(cd frontend && npm run build >/dev/null)
rsync -az -e "$SSH" --exclude "*.map" frontend/dist/ $H:public_html/hpk.pcmdwp.at/  # kein --delete: .htaccess bleibt
rsync -az -e "$SSH" --exclude .env --exclude .venv --exclude __pycache__ backend deploy/hpk-watchdog.sh $H:hpk/
$SSH $H 'cd hpk/backend && (test -d .venv || python3 -m venv .venv) && .venv/bin/pip -q install -r requirements.txt \
  && mkdir -p ~/.tmp ~/www_logs/hpk.pcmdwp.at && install -m755 ../hpk-watchdog.sh ~/bin/hpk-watchdog.sh \
  && (crontab -l | grep -q hpk-watchdog || (crontab -l; echo "* * * * * ~/bin/hpk-watchdog.sh") | crontab -) \
  && (crontab -l | grep -q app.weekly || (crontab -l; echo "0 7 * * 1 cd ~/hpk/backend && set -a && . ./.env && set +a && .venv/bin/python -m app.weekly >> ~/www_logs/hpk.pcmdwp.at/weekly.log 2>&1") | crontab -) \
  && { kill $(cat ~/.tmp/hpk.pid) 2>/dev/null; rm -f ~/.tmp/hpk.pid; ~/bin/hpk-watchdog.sh; }'  # restart now, cron keeps it alive

#!/bin/sh
set -eu

CRON_SCHEDULE="${CRON_SCHEDULE:-0 10 * * *}"
RUN_ON_STARTUP="${RUN_ON_STARTUP:-false}"
RUN_DEPARTMENT_NEWS="${RUN_DEPARTMENT_NEWS:-false}"
TZ="${TZ:-UTC}"
LOG_DIR="/var/log/cron"
LOG_FILE="${LOG_DIR}/ai-news-bot.log"

mkdir -p "${LOG_DIR}" /app/output
touch "${LOG_FILE}"

if [ -f "/usr/share/zoneinfo/${TZ}" ]; then
  ln -snf "/usr/share/zoneinfo/${TZ}" /etc/localtime
  echo "${TZ}" > /etc/timezone
fi

python - <<'PY'
import os
import shlex

output_path = "/usr/local/bin/ai-news-bot-env.sh"
with open(output_path, "w", encoding="utf-8") as env_file:
    env_file.write("#!/bin/sh\n")
    for key, value in sorted(os.environ.items()):
        env_file.write(f"export {key}={shlex.quote(value)}\n")
PY
chmod +x /usr/local/bin/ai-news-bot-env.sh

cat > /usr/local/bin/run-ai-news-bot.sh <<'EOF'
#!/bin/sh
set -eu
. /usr/local/bin/ai-news-bot-env.sh
cd /app
started_at="$(date -Iseconds)"
echo "{\"event\":\"run_start\",\"ts\":\"${started_at}\"}" >> /var/log/cron/ai-news-bot.log
if python main.py >> /var/log/cron/ai-news-bot.log 2>&1; then
  finished_at="$(date -Iseconds)"
  echo "{\"event\":\"run_end\",\"ts\":\"${finished_at}\",\"status\":\"success\"}" >> /var/log/cron/ai-news-bot.log
else
  exit_code="$?"
  finished_at="$(date -Iseconds)"
  echo "{\"event\":\"run_end\",\"ts\":\"${finished_at}\",\"status\":\"failed\",\"exit_code\":${exit_code}}" >> /var/log/cron/ai-news-bot.log
  exit "${exit_code}"
fi
EOF
chmod +x /usr/local/bin/run-ai-news-bot.sh

cat > /etc/cron.d/ai-news-bot <<EOF
SHELL=/bin/sh
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
TZ=${TZ}
${CRON_SCHEDULE} root /usr/local/bin/run-ai-news-bot.sh
EOF
chmod 0644 /etc/cron.d/ai-news-bot

echo "ai-news-bot scheduler configured"
echo "timezone: ${TZ}"
echo "schedule: ${CRON_SCHEDULE}"
echo "startup run: ${RUN_ON_STARTUP}"
echo "department runs: ${RUN_DEPARTMENT_NEWS}"

if [ "${RUN_ON_STARTUP}" = "true" ]; then
  echo "running initial digest..."
  /usr/local/bin/run-ai-news-bot.sh || true
fi

cron
exec tail -F "${LOG_FILE}"

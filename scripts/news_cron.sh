#!/bin/bash
# Refresh the landing page's news feed and ship it through the deploy pipeline.
#
# Flow: fetch latest CVE/AI/cyber -> assets/news.json -> commit+push (only if
# changed) -> GitHub webhook -> auto-deploy.sh -> /var/www/jebat.online.
#
# Cron (runs on the host that holds the git checkout, .65):
#   0 */6 * * * cd /var/www/jebat-core && ./scripts/news_cron.sh >> /var/log/jebat-news.log 2>&1
set -euo pipefail
cd "$(dirname "$0")/.."

python3 scripts/fetch_news.py

if git diff --quiet -- assets/news.json; then
  echo "news.json unchanged, nothing to ship"
  exit 0
fi

git add assets/news.json
git commit -q -m "chore(news): refresh intel feed $(date -u +%F)"
git push origin main
echo "pushed refreshed news.json"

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

# Take other people's commits (deploys, feed fixes) before making our own:
# otherwise our push is rejected and the feed silently freezes.
git pull --rebase --autostash origin main

python3 scripts/fetch_news.py

if git diff --quiet -- assets/news.json; then
  echo "news.json unchanged, nothing to ship"
  exit 0
fi

# Bust the browser cache for news.json without a hand-bumped ?v=: stamp
# index.html with the content hash of news.json and ship both in one commit.
stamp=$(sha256sum assets/news.json | cut -c1-7)
sed -i -E "s#(assets/news\.json\?v=)[0-9a-f]{7}#\1${stamp}#" index.html
git add assets/news.json index.html
git commit -q -m "chore(news): refresh intel feed $(date -u +%F)"
git push origin main
echo "pushed refreshed news.json"

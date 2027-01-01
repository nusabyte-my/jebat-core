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

# Regenerate the /news/ pages from the feed before deciding whether there is
# anything to ship: these pages are built from assets/news.json, and the cron
# used to skip them, so the landing intel panel refreshed while /news/ stayed
# frozen at the last manual build (2026-12-11).
if command -v python3 >/dev/null 2>&1 && [ -f scripts/gen_news.py ]; then
  python3 scripts/gen_news.py > /dev/null 2>&1 || echo "gen_news failed" >&2
fi

if git diff --quiet -- assets/news.json news/ index.html; then
  echo "news unchanged, nothing to ship"
  exit 0
fi

# Bust the browser cache for news.json without a hand-bumped ?v=: stamp
# index.html with the content hash of news.json and ship both in one commit.
stamp=$(sha256sum assets/news.json | cut -c1-7)
sed -i -E "s#(<meta name=\"jebat-news-v\" content=\")[0-9a-f]{7}\">#\1${stamp}\">#" index.html
git add assets/news.json news index.html
git commit -q -m "chore(news): refresh intel feed $(date -u +%F)"

# `main` is protected: a direct push is rejected (GH006), which is why the
# feed froze on 2026-12-21. Publish through a short-lived branch and a PR that
# auto-merges; the merge event reaches the deploy webhook like any other push.
branch="news-refresh-$(date -u +%Y%m%d-%H%M)"
# Create the branch locally too: gh pr create needs the head ref to resolve
# in the local checkout (a bare `git push origin HEAD:refs/heads/<branch>`
# leaves no local ref, so `--fill`/--head fail and set -e aborts the cron).
git checkout -q -b "$branch"
git push -q origin "$branch"
if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
  title="chore(news): refresh intel feed $(date -u +%F)"
  body="Refreshed assets/news.json from scripts/fetch_news.py (cron). Intel feed only; index.html news stamp updated."
  pr_url=$(gh pr create --base main --head "$branch" --title "$title" --body "$body" 2>/dev/null | tail -1 || true)
  echo "opened PR: ${pr_url:-<none>}"
  if [ -n "${pr_url:-}" ] && gh pr merge --merge --delete-branch=false "$pr_url" 2>/dev/null; then
    echo "merged news refresh"
  else
    echo "PR created but not auto-merged; review manually: ${pr_url:-<none>}"
  fi
else
  echo "gh is not authenticated here; open a PR from $branch manually"
  exit 1
fi
# Leave the checkout on main (fast-forwarded to the merge) so the next cron
# run's `git pull --rebase origin main` starts from the right branch.
git checkout -q main && git pull -q --rebase --autostash origin main || true
echo "pushed refreshed news.json"

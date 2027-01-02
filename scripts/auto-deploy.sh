#!/bin/bash
# auto-deploy.sh — GitHub push webhook deployer for JEBAT.
#
# Topology (2026-09):
#   .65 (nusabyte.cloud)  = PUBLIC host. Runs nginx for jebat.online, holds the
#                           git checkout, and receives the GitHub push webhook.
#                           It does NOT run the API.
#   .206 (nusabytePro)    = API host. Runs PM2 `jebat-api` on :8000. Has NO git
#                           repo. .65 tunnels :8000 -> .206 for public /api/.
#
# This script runs on .65. It updates the local git checkout, then propagates
# ONLY the files changed in the pushed commit range to .206 (targeted rsync,
# never --delete on the whole tree — .206 carries untracked dirs like
# integrations/pi and packages/jebat-cli/dist that .65 does not have), backs up
# the current .206 state first for rollback, and restarts the live API there.
#
# If it is ever run directly on the API host (pm2 jebat-api present locally),
# it detects that and restarts in place instead of propagating.
set -euo pipefail

REPO_DIR="${JEBAT_REPO_DIR:-/var/www/jebat-core}"
WEB_DIR="${JEBAT_WEB_DIR:-/var/www/jebat.online}"

# API host (where the real jebat-api PM2 process lives).
API_HOST="${JEBAT_API_HOST:?set JEBAT_API_HOST (user@host)}"
API_DIR="${JEBAT_API_DIR:-/var/www/jebat-core}"
API_PORT="${JEBAT_API_PORT:-8000}"
API_PM2_NAME="${JEBAT_PM2_NAME:-jebat-api}"
# All PM2 apps that must reload code after a deploy (api, mcp server, webui).
PM2_APPS="${JEBAT_PM2_APPS:-jebat-api jebat-mcp jebat-webui}"

SSH_OPTS="-o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10"

START_TIME=$(date +%s)
COMMIT="${JEBAT_DEPLOY_COMMIT:-unknown}"
DELIVERY="${JEBAT_DEPLOY_DELIVERY:-unknown}"

echo "[$(date)] JEBAT auto-deploy starting (commit=$COMMIT delivery=$DELIVERY)"

cd "$REPO_DIR"

# ── 1. Advance the git checkout, capture the changed range ────────────────
echo "[1/6] Updating git checkout..."
OLD=$(git rev-parse HEAD)
git fetch --quiet origin main
git reset --hard --quiet origin/main
NEW=$(git rev-parse HEAD)
SHORT=$(git rev-parse --short HEAD)
echo "  $OLD -> $NEW ($SHORT)"

# Diff against what the TARGET actually runs, not merely the last push.
# Diffing OLD..NEW alone silently leaves a host behind whenever an earlier
# deploy skipped it, because the stamp still advances each run and every
# later diff starts from a base the target never received.
# Read the target's current stamp. When this script runs ON the API host the
# ssh is to ourselves and may be refused, so fall back to a local read.
TARGET_BASE=$(ssh $SSH_OPTS "$API_HOST" "cat '$API_DIR/.jebat-deploy-commit' 2>/dev/null" 2>/dev/null || true)
if [ -z "$TARGET_BASE" ]; then
    TARGET_BASE=$(cat "$API_DIR/.jebat-deploy-commit" 2>/dev/null || true)
fi
SYNC_FULL=0
if [ -n "$TARGET_BASE" ] && git rev-parse --verify --quiet "${TARGET_BASE}^{commit}" >/dev/null 2>&1; then
    BASE=$(git rev-parse "${TARGET_BASE}^{commit}")
    echo "  target reports $TARGET_BASE — diffing from that commit"
else
    SYNC_FULL=1
    echo "  target state unknown — syncing the full tracked tree"
fi

if [ "$SYNC_FULL" = "1" ]; then
    EXISTING=$(git ls-files)
    DELETED=""
    ALL_CHANGED="$EXISTING"
else
    EXISTING=$(git diff --name-only --diff-filter=ACMRT "$BASE" "$NEW" || true)
    DELETED=$(git diff --name-only --diff-filter=D "$BASE" "$NEW" || true)
    ALL_CHANGED=$(git diff --name-only "$BASE" "$NEW" || true)
fi

if [ -z "$ALL_CHANGED" ]; then
    echo "  target already matches $SHORT; nothing to propagate."
fi

# ── 2. Install deps locally if requirements changed ───────────────────────
if echo "$ALL_CHANGED" | grep -qE '^(requirements[^/]*\.txt|pyproject\.toml)$'; then
    echo "[2/6] requirements changed — installing deps on .65..."
    REQ="requirements.txt"; [ -f requirements.prod.txt ] && REQ="requirements.prod.txt"
    if [ -f .venv/bin/pip ]; then .venv/bin/pip install -r "$REQ" --quiet || true
    else pip install -r "$REQ" --quiet --break-system-packages || true; fi
else
    echo "[2/6] no dependency changes; skipping local pip."
fi

# ── 3. Site pages + static assets (served by nginx on .65) ────────────────
# The web root is NOT a git checkout — it is a plain static directory that
# nginx serves. Copy every served page AND mirror assets/ so image changes
# ship too. Listing only index.html here silently froze docs.html, install.html
# at whatever was uploaded by hand — they drifted for weeks while the rest of
# the stack moved on.
# 404.html is deliberately absent: it exists only on the server and is not in
# the repo, so copying the repo's root HTML must never delete or overwrite it.
echo "[3/6] Updating site pages + assets..."
# Every page nginx serves from the repo root. proof, changelog and v3 were
# missing here, so a push updated them in git and left the live site serving
# the homepage fallback for those URLs.
SITE_PAGES="index.html docs.html install.html harness.html proof.html changelog.html about.html v3.html PITCH_DECK.html"
# Any other root .html in the repo must also be shipped; fail loudly rather
# than silently freezing a page (the failure mode this list once caused).
for _h in *.html; do
    [ -f "$_h" ] || continue
    case " $SITE_PAGES " in *" $_h "*) ;; *) echo "auto-deploy: root page $_h not in SITE_PAGES; add it" >&2; exit 1 ;; esac
done
# Root files crawlers and agents read. Each is copied only if it exists in the
# repo, so a file that lives only on the server is never deleted.
SITE_FILES="llms.txt sitemap.xml robots.txt changelog.xml BingSiteAuth.xml"
for page in $SITE_PAGES $SITE_FILES; do
    if [ -f "$page" ]; then
        cp "$page" "$WEB_DIR/$page"
        echo "  $page updated"
    fi
done
# IndexNow key: the protocol reads the key at https://<host>/<key>.txt
if [ -f ".well-known/indexnow-key.txt" ]; then
    _ik=$(tr -d '[:space:]' < .well-known/indexnow-key.txt)
    cp .well-known/indexnow-key.txt "$WEB_DIR/$_ik.txt" && echo "  indexnow key $_ik.txt"
fi
# Static page folders that live in the repo. Mirrored with --delete inside each
# folder only; legal/_src/ (the page sources) is not served. v3/ is the CSS/JS
# the v3 landing page loads next to its html. vs/, learn/, use/ are content pages.
for dir in legal landing .well-known v3 vs learn use; do
    if [ -d "$dir" ]; then
        mkdir -p "$WEB_DIR/$dir"
        if command -v rsync &>/dev/null; then
            rsync -a --delete --exclude '_src/' "$REPO_DIR/$dir/" "$WEB_DIR/$dir/"
        else
            cp -a "$REPO_DIR/$dir/." "$WEB_DIR/$dir/"
            rm -rf "$WEB_DIR/$dir/_src"
        fi
        echo "  $dir/ mirrored"
    fi
done
# The news feed is generated pages under news/ (index + one dir per lane), so
# it needs the same mirror treatment as assets: without it nginx's try_files
# fallback answers every /news/ URL with the landing page.
if [ -d news ]; then
    if command -v rsync &>/dev/null; then
        rsync -a --delete "$REPO_DIR/news/" "$WEB_DIR/news/"
    else
        rm -rf "$WEB_DIR/news"
        cp -a "$REPO_DIR/news" "$WEB_DIR/news"
    fi
    echo "  news mirrored ($(find "$WEB_DIR/news" -name '*.html' | wc -l) pages)"
fi
if [ -d assets ]; then
    mkdir -p "$WEB_DIR/assets"
    # --delete keeps the web root from accumulating orphaned images; scope is
    # the assets dir only, never the whole site.
    if command -v rsync &>/dev/null; then
        rsync -a --delete "$REPO_DIR/assets/" "$WEB_DIR/assets/"
    else
        cp -a "$REPO_DIR/assets/." "$WEB_DIR/assets/"
    fi
    echo "  assets mirrored ($(du -sh "$WEB_DIR/assets" 2>/dev/null | cut -f1))"
fi
# 3b. Retire legacy landing variants and orphaned Next.js exports. These pages
# were never linked from the current site and carried unique canonicals; until
# removed they served 200 with content the sitemap does not list.
for _old in PITCH_DECK.html v3.html v3 landing/index.html agent demo dashboard setup enterprise guides; do
    if [ -e "$WEB_DIR/$_old" ]; then
        rm -rf "$WEB_DIR/$_old"
        echo "  retired $_old"
    fi
done
chown -R www-data:www-data "$WEB_DIR" 2>/dev/null || true

# ── 4. Decide propagation target ──────────────────────────────────────────
# Only treat the API as local if it is actually RUNNING here. A stale or
# stopped PM2 entry is not a deployment target: on .65 there is a leftover
# stopped `jebat-api`, and trusting `pm2 describe` made the webhook restart
# nothing while the tunnel to .206 made the health check pass anyway.
pm2_online() {
    command -v pm2 &>/dev/null || return 1
    pm2 jlist 2>/dev/null | python3 -c '
import sys, json
try: apps = json.load(sys.stdin)
except Exception: sys.exit(1)
name = sys.argv[1]
for a in apps:
    if a.get("name") == name and a.get("pm2_env", {}).get("status") == "online":
        sys.exit(0)
sys.exit(1)
' "$1"
}

if pm2_online "$API_PM2_NAME"; then
    echo "[4/6] $API_PM2_NAME is online here — restarting in place."
    for app in $PM2_APPS; do
        pm2_online "$app" && pm2 restart "$app" --update-env || true
    done
    pm2 save --force || true
    echo "$SHORT" > "$API_DIR/.jebat-deploy-commit" 2>/dev/null || true
    HEALTH_URL="http://127.0.0.1:$API_PORT/health"
    HEALTH_HOST=""
else
    echo "[4/6] $API_PM2_NAME not online here — propagating to $API_HOST..."
    # 4a. Back up the files we are about to change on the API host.
    BK="/root/jebat-deploy-backup-$(date +%s)"
    ssh $SSH_OPTS "$API_HOST" "mkdir -p '$BK' && cd '$API_DIR' && \
        printf '%s\n' '$ALL_CHANGED' | tar czf '$BK/pre.tgz' --ignore-failed-read -T - 2>/dev/null; \
        echo \"  backup: $BK/pre.tgz (\$(du -h '$BK/pre.tgz' 2>/dev/null | cut -f1))\"" || \
        echo "  WARNING: backup failed (continuing)"

    # 4b. Targeted rsync of existing changed files (NO --delete on the tree).
    if [ -n "$EXISTING" ]; then
        printf '%s\n' "$EXISTING" | while read -r f; do [ -f "$f" ] && echo "$f"; done \
            > /tmp/jebat-deploy-files.txt
        N=$(wc -l < /tmp/jebat-deploy-files.txt)
        echo "  rsyncing $N changed file(s) to $API_HOST:$API_DIR"
        # 123 = some files skipped (vanished locally, dir/file mismatch on
        # target); report it, never abort — the stamp/verify block below
        # catches a half-shipped tree, and the restart must still happen.
        rsync -az --files-from=/tmp/jebat-deploy-files.txt \
            -e "ssh $SSH_OPTS" "$REPO_DIR/" "$API_HOST:$API_DIR/" \
            || echo "  WARNING: rsync reported errors (continuing)"
    fi

    # 4c. Remove files deleted in the commit range (tracked deletions only).
    # A stale path can be a DIRECTORY on the target (a file git deleted may
    # have been re-created as a dir) — `rm -f` then exits 123 and, under
    # pipefail, aborts the whole script BEFORE the PM2 restart below. That
    # exact failure (j3b4t-p3nt3st-cli) silently skipped restarts on every
    # push until fixed 2026-11-29. rm -rf -- clears file-or-dir alike, and
    # the guard turns any residual deletion failure into a warning, never a
    # deploy abort: restart must run on every push.
    if [ -n "$DELETED" ]; then
        echo "  removing $(echo "$DELETED" | wc -l) deleted file(s) on $API_HOST"
        printf '%s\n' "$DELETED" | ssh $SSH_OPTS "$API_HOST" \
            "cd '$API_DIR' && xargs -r rm -rf --" \
            || echo "  WARNING: some deletions failed on $API_HOST (continuing)"
    fi

    # 4d. Install deps on the API host if requirements changed.
    if echo "$ALL_CHANGED" | grep -qE '^(requirements[^/]*\.txt|pyproject\.toml)$'; then
        echo "  installing deps on $API_HOST..."
        ssh $SSH_OPTS "$API_HOST" "cd '$API_DIR' && \
            { [ -f .venv/bin/pip ] && .venv/bin/pip install -r requirements.txt --quiet \
              || pip install -r requirements.txt --quiet --break-system-packages; } || true"
    fi

    # 4e. Restart every live JEBAT service on the remote host (api, mcp, webui).
    echo "[5/6] Restarting [$PM2_APPS] on $API_HOST..."
    ssh $SSH_OPTS "$API_HOST" "cd '$API_DIR' && for app in $PM2_APPS; do \
        pm2 describe \$app >/dev/null 2>&1 && pm2 restart \$app --update-env; done && \
        pm2 save --force" || echo "  WARNING: pm2 restart failed on $API_HOST"
    HEALTH_URL="http://127.0.0.1:$API_PORT/health"
    HEALTH_HOST="$API_HOST"
    # Stamp the target with the commit we just shipped. Health alone cannot
    # prove the new code landed (a tunnel can answer for a host we never
    # touched), so verify a marker that only this run could have written.
    DEPLOY_STAMP="$SHORT"
    ssh $SSH_OPTS "$API_HOST" "echo '$SHORT' > '$API_DIR/.jebat-deploy-commit'" || \
        echo "  WARNING: could not write deploy stamp on $API_HOST"
fi

# ── 6. Verify ─────────────────────────────────────────────────────────────
echo "[6/6] Verifying..."
# The API warm-up thread loads the advisor checkpoint (250 MB+) right after
# restart, which saturates an 8-core box for 60-90s. A single health probe
# fired into that window times out and reports a deploy as failed even though
# the code landed and the service is fine. Poll with a deadline instead.
probe_health() {
    if [ -n "$HEALTH_HOST" ]; then
        ssh $SSH_OPTS "$HEALTH_HOST" "curl -sf --max-time 8 '$HEALTH_URL'" 2>/dev/null
    else
        curl -sf --max-time 8 "$HEALTH_URL" 2>/dev/null
    fi
}
HEALTH=""
for attempt in $(seq 1 18); do
    sleep 5
    HEALTH=$(probe_health || true)
    if echo "$HEALTH" | grep -q healthy; then
        [ "$attempt" -gt 1 ] && echo "  (healthy after $((attempt * 5))s warm-up)"
        break
    fi
    HEALTH=""
done
echo "  API health: ${HEALTH:-unreachable}"

# Prove the code actually landed where we claimed to deploy it.
CODE_OK=1
STAMP=""
if [ -n "$HEALTH_HOST" ]; then
    STAMP=$(ssh $SSH_OPTS "$HEALTH_HOST" "cat '$API_DIR/.jebat-deploy-commit' 2>/dev/null" || true)
else
    STAMP=$(cat "$API_DIR/.jebat-deploy-commit" 2>/dev/null || true)
fi
if [ "$STAMP" != "$SHORT" ]; then
    echo "  ❌ deploy stamp mismatch: expected $SHORT, found '${STAMP:-none}'"
    CODE_OK=0
else
    echo "  ✅ deploy stamp matches (${SHORT})"
fi

if [ -n "$ALL_CHANGED" ]; then
    # `|| true` is required: grep exits 1 on no match and pipefail would
    # otherwise abort the whole script after an otherwise successful deploy.
    PROBE=$(printf '%s\n' "$ALL_CHANGED" | { grep -E '\.py$' || true; } | head -1)
    if [ -n "$PROBE" ]; then
        if [ -n "$HEALTH_HOST" ]; then
            REMOTE=$(ssh $SSH_OPTS "$HEALTH_HOST" "md5sum '$API_DIR/$PROBE' 2>/dev/null | cut -d' ' -f1" || true)
        else
            REMOTE=$(md5sum "$REPO_DIR/$PROBE" 2>/dev/null | cut -d' ' -f1)
        fi
        LOCAL=$(md5sum "$REPO_DIR/$PROBE" 2>/dev/null | cut -d' ' -f1)
        if [ -n "$LOCAL" ] && [ "$REMOTE" = "$LOCAL" ]; then
            echo "  ✅ code verified on target: $PROBE"
        else
            echo "  ❌ code mismatch on target: $PROBE"
            CODE_OK=0
        fi
    fi
fi

END_TIME=$(date +%s)
ELAPSED=$((END_TIME - START_TIME))

if echo "$HEALTH" | grep -q healthy && [ "$CODE_OK" = "1" ]; then
    echo "[$(date)] deploy SUCCESS ($ELAPSED s) commit=$SHORT"
    { echo "JEBAT_DEPLOY_RESULT=success"; echo "JEBAT_DEPLOY_COMMIT=$SHORT"; echo "JEBAT_DEPLOY_TIME=$ELAPSED"; } \
        > /tmp/jebat-deploy-last.json
else
    echo "[$(date)] deploy FAILED — API not healthy ($ELAPSED s) commit=$SHORT"
    { echo "JEBAT_DEPLOY_RESULT=failed"; echo "JEBAT_DEPLOY_COMMIT=$SHORT"; echo "JEBAT_DEPLOY_TIME=$ELAPSED"; } \
        > /tmp/jebat-deploy-last.json
    exit 1
fi
bash "$REPO_DIR/scripts/indexnow-ping.sh" >/dev/null 2>&1 || true


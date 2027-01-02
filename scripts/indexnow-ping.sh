#!/usr/bin/env bash
# indexnow-ping.sh — notify Bing/Yandex about changed URLs (IndexNow, keyless login).
# Usage: bash scripts/indexnow-ping.sh  (after a deploy; reads sitemap.xml)
set -euo pipefail
KEY_FILE=".well-known/indexnow-key.txt"
[ -f "$KEY_FILE" ] || { echo "indexnow: no key file, skip"; exit 0; }
KEY=$(tr -d '[:space:]' < "$KEY_FILE")
HOST="jebat.online"
URLS=$(grep -o '<loc>[^<]*</loc>' sitemap.xml | sed 's/<[^>]*>//g' | head -100)
[ -n "$URLS" ] || exit 0
BODY=$(python3 -c "import json,sys; print(json.dumps({'host':'$HOST','key':'$KEY','urlList':sys.argv[1].split()}))" "$URLS")
curl -s -m 10 -o /dev/null -w 'indexnow: %{http_code}\n' -X POST "https://api.indexnow.org/indexnow" \
  -H "Content-Type: application/json; charset=utf-8" -d "$BODY" || true

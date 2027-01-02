#!/usr/bin/env bash
# seo-monitor.sh — weekly SEO/AEO health check for jebat.online. Read-only; no tokens.
# Usage: bash scripts/seo-monitor.sh   (exit 1 if any check fails)
set -uo pipefail
SITE="${JEBAT_SITE:-https://jebat.online}"
fail=0
chk() { # name expected actual
  if [ "$2" = "$3" ]; then printf 'ok   %-28s %s\n' "$1" "$3"; else printf 'FAIL %-28s got=%s want=%s\n' "$1" "$3" "$2"; fail=1; fi
}
ge() { # name min actual
  if [ "${3:-0}" -ge "$2" ] 2>/dev/null; then printf 'ok   %-28s %s\n' "$1" "$3"; else printf 'FAIL %-28s got=%s want>=%s\n' "$1" "${3:-0}" "$2"; fail=1; fi
}
code=$(curl -s -o /dev/null -w '%{http_code}' -m 10 "$SITE/"); chk "home 200" 200 "$code"
sm=$(curl -s -m 10 "$SITE/sitemap.xml" | grep -c '<url>'); ge "sitemap urls" 25 "$sm"
rb=$(curl -s -m 10 "$SITE/robots.txt" | grep -cE 'GPTBot|ClaudeBot|PerplexityBot'); ge "ai crawlers allowed" 3 "$rb"
rb2=$(curl -s -m 10 "$SITE/robots.txt" | grep -c 'news/sitemap.xml'); chk "news sitemap declared" 1 "$rb2"
ll=$(curl -s -m 10 "$SITE/llms.txt" | grep -oE 'Version [0-9]+\.[0-9]+\.[0-9]+' | head -1); printf 'info %-28s %s\n' "llms.txt" "${ll:-missing}"
# the bare URL is CDN-cached for 24h; pages fetch assets/news.json?v=<meta stamp>. Use the stamp.
nv=$(curl -s -m 10 "$SITE/" | grep -o 'name="jebat-news-v" content="[^"]*"' | sed 's/.*content="//;s/"//')
up=$(curl -s -m 10 "$SITE/assets/news.json?v=${nv}" | python3 -c "import json,sys;print(json.load(sys.stdin).get('updated','')[:16])" 2>/dev/null)
# news.json updated is UTC without a zone suffix; parse it as UTC, not local time
age=$(( ( $(date +%s) - $(date -u -d "${up}Z" +%s 2>/dev/null || echo 0) ) / 3600 )); if [ -n "$up" ] && [ "$age" -lt 8 ] && [ "$age" -ge 0 ]; then printf 'ok   %-28s %s (%sh old)\n' "news updated" "$up" "$age"; else printf 'FAIL %-28s %s (age %sh)\n' "news updated" "${up:-none}" "$age"; fail=1; fi
ld=$(curl -s -m 10 "$SITE/" | python3 -c "import re,json,sys;d=sys.stdin.read();[json.loads(m) for m in re.findall(r'<script type=\"application/ld\\+json\">(.*?)</script>',d,re.S)];print('ok')" 2>/dev/null); chk "home json-ld parses" ok "$ld"
for u in PITCH_DECK.html v3.html landing/ agent/; do
  c=$(curl -s -o /dev/null -w '%{http_code}' -m 10 "$SITE/$u"); chk "301 $u" 301 "$c"
done
for p in vs/claude-code.html learn/mcp-approval-gate.html use/pentest-approval-queue.html; do
  c=$(curl -s -o /dev/null -w '%{http_code}' -m 10 "$SITE/$p"); chk "200 $p" 200 "$c"
done
if command -v npm >/dev/null 2>&1; then
  nv=$(npm view @nusabyte/jebat version 2>/dev/null | tail -1); printf 'info %-28s %s\n' "npm latest" "${nv:-unknown}"
  dl=$(curl -s -m 10 https://api.npmjs.org/downloads/point/last-month/@nusabyte/jebat | python3 -c "import json,sys;print(json.load(sys.stdin).get('downloads',0))" 2>/dev/null)
  ge "npm downloads / month" 400 "${dl:-0}"
fi
[ "$fail" = 0 ] && echo "ALL OK" || echo "SOME CHECKS FAILED"; exit $fail

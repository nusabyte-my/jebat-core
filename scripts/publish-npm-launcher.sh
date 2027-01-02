#!/usr/bin/env bash
# Publish the @nusabyte/jebat npm launcher (jebat-npm/). Usage:
#   bash scripts/publish-npm-launcher.sh --dry-run
#   bash scripts/publish-npm-launcher.sh            (publish + wait for registry)
# Requires: npm login (or NPM_TOKEN) with write access to @nusabyte.
set -euo pipefail
cd "$(dirname "$0")/.."
DIR="jebat-npm"
VER=$(node -p "require('./$DIR/package.json').version")
echo "==> @nusabyte/jebat@$VER  (launcher)"
cd "$DIR"
node ./bin/jebat.js --version
npm pack --dry-run >/dev/null
if [ "${1:-}" = "--dry-run" ]; then echo "dry run only"; exit 0; fi
npm publish --access public
# npm stages the version (PUT 202); poll until it is live before returning.
for i in $(seq 1 30); do
    live=$(npm view @nusabyte/jebat version 2>/dev/null | tail -1)
    if [ "$live" = "$VER" ]; then echo "registry live: $live"; exit 0; fi
    sleep 10
done
echo "warning: @nusabyte/jebat@$VER not live after 5 min (registry shows $(npm view @nusabyte/jebat version 2>/dev/null | tail -1))" >&2
exit 1

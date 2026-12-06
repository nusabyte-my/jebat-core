#!/usr/bin/env bash
# Dev runner: vite + the Tauri shell in one command.
#
# A debug Tauri build loads devUrl (http://localhost:5173), so the vite dev
# server must be up before the shell starts. This script starts vite, waits for
# it to answer, runs the shell, and kills vite on exit.
#
# Usage: scripts/dev.sh

set -euo pipefail
cd "$(dirname "$0")/.."

ROOT="$PWD"
VITE_PID=""

cleanup() {
  if [ "$STARTED_VITE" = "1" ] && [ -n "$VITE_PID" ] && kill -0 "$VITE_PID" 2>/dev/null; then
    kill "$VITE_PID" 2>/dev/null || true
    wait "$VITE_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

if [ ! -d ui/node_modules ]; then
  echo "[dev] installing ui deps"
  (cd ui && npm install)
fi

# Reuse an already-running vite (another dev session) instead of failing on
# "Port 5173 is already in use" - and never kill a server we didn't start.
STARTED_VITE=0
if curl -sf -o /dev/null http://localhost:5173; then
  echo "[dev] reusing vite already running on :5173"
else
  echo "[dev] starting vite"
  (cd ui && npm run dev) &
  VITE_PID=$!
  STARTED_VITE=1
fi

for _ in $(seq 1 60); do
  curl -sf -o /dev/null http://localhost:5173 && break
  sleep 0.5
done
if ! curl -sf -o /dev/null http://localhost:5173; then
  echo "[dev] vite did not come up on :5173" >&2
  exit 1
fi
echo "[dev] vite ready on :5173"

if [ -z "${DISPLAY:-}" ] && [ -z "${WAYLAND_DISPLAY:-}" ]; then
  echo "[dev] warning: no DISPLAY/WAYLAND_DISPLAY; the window cannot open" >&2
fi

echo "[dev] starting JEBAT shell"
cd "$ROOT/src-tauri"
cargo run

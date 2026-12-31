#!/usr/bin/env bash
# setup-tailscale-mount.sh — make a laptop folder reachable on a VPS as /srv/rog.
#
# Documents and prepares; it never shares your whole home, never enables
# Tailscale Funnel, and never runs a destructive mount by default.
#
# Usage:
#   sudo ./setup-tailscale-mount.sh install   # write the systemd mount unit
#   ./setup-tailscale-mount.sh check          # verify tools + state
#   sudo ./setup-tailscale-mount.sh unmount   # undo the automount
#
# See docs/REMOTE-WORK.md for the full runbook.
set -euo pipefail

SRC="${JEBAT_ROG_URL:-http://100.100.100.100:8080/<tailnet>/<laptop>/rog}"
MOUNT_POINT="${JEBAT_ROG_MOUNT:-/srv/rog}"
UNIT="/etc/systemd/system/srv-rog.mount"

usage() {
    echo "usage: $0 <install|check|unmount>"
    echo "  install   write $UNIT and reload systemd (does not mount yet)"
    echo "  check     report tailscale/davfs2 state and whether $MOUNT_POINT is mounted"
    echo "  unmount   stop and remove the automount unit"
}

cmd_check() {
    echo "== tools =="
    command -v tailscale >/dev/null && tailscale version | head -1 || echo "tailscale: MISSING"
    command -v mount.davfs >/dev/null || command -v mount.davfs2 >/dev/null \
        && echo "davfs2: present" || echo "davfs2: MISSING (install davfs2)"
    echo "== tailscale =="
    tailscale status --json 2>/dev/null | python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    print("not connected"); raise SystemExit(0)
print("self:", (d.get("Self") or {}).get("DNSName", "?").rstrip("."))
print("peers:", len(d.get("Peer") or {}))
' || echo "not connected"
    echo "== mount =="
    if mountpoint -q "$MOUNT_POINT"; then
        echo "$MOUNT_POINT is mounted"
    else
        echo "$MOUNT_POINT is NOT mounted"
    fi
}

cmd_install() {
    if ! command -v mount.davfs >/dev/null && ! command -v mount.davfs2 >/dev/null; then
        echo "install davfs2 first: apt-get install davfs2  (or pacman -S davfs2)" >&2
        exit 1
    fi
    cat > "$UNIT" <<EOF
[Unit]
Description=Taildrive folder for JEBAT (Rog laptop)
After=network-online.target tailscaled.service
Wants=network-online.target

[Mount]
What=$SRC
Where=$MOUNT_POINT
Type=davfs
Options=_netdev,noauto,user,rw,uid=$(id -u jebat),gid=$(id -g jebat),allow_other

[Install]
WantedBy=multi-user.target
EOF
    mkdir -p "$MOUNT_POINT"
    systemctl daemon-reload
    systemctl enable srv-rog.mount
    echo "written $UNIT (enable only; start with: systemctl start srv-rog.mount)"
}

cmd_unmount() {
    systemctl disable --now srv-rog.mount 2>/dev/null || true
    rm -f "$UNIT"
    systemctl daemon-reload
    echo "removed $UNIT"
}

case "${1:-}" in
    install) cmd_install ;;
    check)   cmd_check ;;
    unmount) cmd_unmount ;;
    *) usage; exit 2 ;;
esac

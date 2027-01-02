#!/usr/bin/env bash
#
# JEBAT Auto-Installer — detects workstation, IDE, CLI, and jebat presence,
# then prompts to install when anything is missing.
#
#   curl -fsSL https://raw.githubusercontent.com/nusabyte-my/jebat-core/main/scripts/autoinstall.sh | bash
#
set -euo pipefail

# ── colors ─────────────────────────────────────────────────────────────
c_banner() { printf '\033[1;35m%s\033[0m\n' "$1"; }
c_step()   { printf '\033[1;36m  ›\033[0m %s\n' "$1"; }
c_ok()     { printf '\033[1;32m  ✓\033[0m %s\n' "$1"; }
c_warn()   { printf '\033[1;33m  !\033[0m %s\n' "$1"; }
c_fail()   { printf '\033[1;31m  ✗\033[0m %s\n' "$1"; }

# ── workstation detection ─────────────────────────────────────────────
detect_workstation() {
  local os arch
  os="$(uname -s 2>/dev/null || echo unknown)"
  arch="$(uname -m 2>/dev/null || echo unknown)"

  case "$os" in
    Linux)     OS_NAME="Linux" ;;
    Darwin)    OS_NAME="macOS" ;;
    MINGW*|MSYS*|CYGWIN*|Windows_NT) OS_NAME="Windows" ;;
    *)         OS_NAME="unknown ($os)" ;;
  esac

  case "$arch" in
    x86_64|amd64)   ARCH="x86_64" ;;
    aarch64|arm64)  ARCH="arm64" ;;
    armv7l|armv7)   ARCH="armv7" ;;
    *)              ARCH="unknown ($arch)" ;;
  esac

  c_step "workstation detected: $OS_NAME / $ARCH"
}

# ── IDE detection ─────────────────────────────────────────────────────
detect_ides() {
  c_step "detecting IDEs"
  local found=0

  # VS Code
  if command -v code >/dev/null 2>&1; then
    c_ok "VS Code: $(command -v code)"
    found=1
  fi

  # Cursor
  if command -v cursor >/dev/null 2>&1 || [ -d "/Applications/Cursor.app" ] 2>/dev/null; then
    c_ok "Cursor: $(command -v cursor 2>/dev/null || echo /Applications/Cursor.app)"
    found=1
  fi

  # Windsurf
  if command -v windsurf >/dev/null 2>&1; then
    c_ok "Windsurf: $(command -v windsurf)"
    found=1
  fi

  # Zed
  if command -v zed >/dev/null 2>&1 || [ -d "/Applications/Zed.app" ] 2>/dev/null; then
    c_ok "Zed: $(command -v zed 2>/dev/null || echo /Applications/Zed.app)"
    found=1
  fi

  # Claude Desktop
  if [ -d "/Applications/Claude.app" ] 2>/dev/null || command -v claude >/dev/null 2>&1; then
    c_ok "Claude Desktop: $(command -v claude 2>/dev/null || echo /Applications/Claude.app)"
    found=1
  fi

  # Kiro
  if command -v kiro >/dev/null 2>&1; then
    c_ok "Kiro: $(command -v kiro)"
    found=1
  fi

  [ "$found" -eq 1 ] || c_warn "no supported IDE found (VS Code, Cursor, Windsurf, Zed, Claude Desktop, Kiro)"
}

# ── CLI detection ─────────────────────────────────────────────────────
detect_cli_tools() {
  c_step "detecting CLI tools"
  local found=0

  if command -v git >/dev/null 2>&1; then c_ok "git: $(command -v git)"; found=1; else c_warn "git: not found"; fi
  if command -v python3 >/dev/null 2>&1; then c_ok "python3: $(command -v python3) ($(python3 --version 2>/dev/null))"; found=1; else c_warn "python3: not found"; fi
  if command -v node >/dev/null 2>&1; then c_ok "node: $(command -v node) ($(node --version 2>/dev/null))"; found=1; else c_warn "node: not found"; fi
  if command -v npm >/dev/null 2>&1; then c_ok "npm: $(command -v npm)"; found=1; else c_warn "npm: not found"; fi
  if command -v curl >/dev/null 2>&1; then c_ok "curl: $(command -v curl)"; found=1; else c_warn "curl: not found"; fi

  [ "$found" -eq 1 ] || c_warn "no CLI tools detected"
}

# ── JEBAT detection ───────────────────────────────────────────────────
detect_jebat() {
  c_step "detecting JEBAT"
  if command -v jebat >/dev/null 2>&1; then
    local ver
    ver="$(jebat --version 2>/dev/null || echo "unknown")"
    c_ok "JEBAT CLI found: $(command -v jebat) ($ver)"
    JEBAT_INSTALLED=1
  else
    c_warn "JEBAT CLI not found"
    JEBAT_INSTALLED=0
  fi
}

# ── prompt ────────────────────────────────────────────────────────────
prompt_install() {
  if [ "${JEBAT_INSTALLED:-0}" -eq 1 ]; then
    c_ok "JEBAT is already installed — nothing to do."
    return 0
  fi

  echo
  c_banner "JEBAT is not installed on this workstation."
  echo
  printf '  Components detected:\n'
  printf '    • Workstation: %s / %s\n' "$OS_NAME" "$ARCH"
  printf '\n'

  if [ "${ASSUME_YES:-0}" -eq 1 ]; then
    c_step "auto-installing (non-interactive / CI)"
    return 0
  fi

  if [ ! -t 1 ]; then
    c_warn "non-interactive terminal — skipping prompt. Re-run with -y to force install."
    return 1
  fi

  printf '\033[1;33m  ?\033[0m Install JEBAT now? [y/N] '
  read -r ans
  case "$ans" in
    y|Y|yes|YES) return 0 ;;
    *) c_warn "install cancelled by user"; return 1 ;;
  esac
}

# ── install ───────────────────────────────────────────────────────────
run_install() {
  c_step "running JEBAT installer"
  local install_url="https://raw.githubusercontent.com/nusabyte-my/jebat-core/main/install.sh"

  # If we're already inside the repo, use the local install.sh
  if [ -f "${PWD}/install.sh" ]; then
    c_ok "using local install.sh"
    bash install.sh "$@"
  else
    c_ok "downloading installer from $install_url"
    curl -fsSL "$install_url" | bash -s -- "$@"
  fi
}

# ── main ──────────────────────────────────────────────────────────────
ASSUME_YES=0
INSTALL_ARGS=""
for a in "$@"; do
  case "$a" in
    -y|--yes|--assume-yes) ASSUME_YES=1 ;;
    --cli|--desktop|--mcp|--all|--ide|--ide=*) INSTALL_ARGS="$INSTALL_ARGS $a" ;;
    *) c_warn "unknown flag: $a (ignored)" ;;
  esac
done

echo
c_banner "🗡️  JEBAT Auto-Installer"
echo

detect_workstation
detect_ides
detect_cli_tools
detect_jebat

if prompt_install; then
  run_install $INSTALL_ARGS
else
  exit 1
fi

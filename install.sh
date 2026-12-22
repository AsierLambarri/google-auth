#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage() {
    cat <<EOF
Usage: ./install.sh [--gnome | --kde | --all]

With no arguments, automatically detects your desktop environment (GNOME or KDE Plasma 6).
EOF
}

MODE=""
case "${1:-}" in
    --gnome) MODE="gnome" ;;
    --kde)   MODE="kde" ;;
    --all)   MODE="all" ;;
    -h|--help) usage; exit 0 ;;
    "")
        DESKTOP="${XDG_CURRENT_DESKTOP:-}"
        if [[ "$DESKTOP" == *KDE* ]] || [[ "$DESKTOP" == *Plasma* ]]; then
            MODE="kde"
        elif [[ "$DESKTOP" == *GNOME* ]]; then
            MODE="gnome"
        elif command -v kpackagetool6 >/dev/null 2>&1; then
            MODE="kde"
        elif command -v gnome-extensions >/dev/null 2>&1; then
            MODE="gnome"
        else
            echo "Could not auto-detect GNOME or KDE Plasma 6."
            usage
            exit 1
        fi
        echo "Auto-detected desktop: $MODE"
        ;;
    *)
        echo "Unknown option: $1"
        usage
        exit 1
        ;;
esac

case "$MODE" in
    gnome) exec "$REPO_DIR/gnome/install.sh" ;;
    kde)   exec "$REPO_DIR/kde/install.sh" ;;
    all)
        "$REPO_DIR/gnome/install.sh"
        "$REPO_DIR/kde/install.sh"
        ;;
esac

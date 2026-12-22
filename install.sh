#!/usr/bin/env bash
set -euo pipefail

# Works both from a local git clone AND piped directly from GitHub:
#   curl -fsSL https://raw.githubusercontent.com/AsierLambarri/google-auth/main/install.sh | bash
#   curl -fsSL https://raw.githubusercontent.com/AsierLambarri/google-auth/main/install.sh | bash -s -- --kde

REPO_SLUG="${GAUTH_REPO:-AsierLambarri/google-auth}"
REPO_BRANCH="${GAUTH_BRANCH:-main}"

SCRIPT_PATH="${BASH_SOURCE[0]:-}"
REPO_DIR=""
if [ -n "$SCRIPT_PATH" ] && [ -f "$SCRIPT_PATH" ]; then
    CAND_DIR="$(cd "$(dirname "$SCRIPT_PATH")" && pwd)"
    if [ -f "$CAND_DIR/gnome/install.sh" ] && [ -f "$CAND_DIR/kde/install.sh" ]; then
        REPO_DIR="$CAND_DIR"
    fi
fi

# Remote bootstrap mode (curl | bash)
if [ -z "$REPO_DIR" ]; then
    if ! command -v curl >/dev/null 2>&1 || ! command -v tar >/dev/null 2>&1; then
        echo "Error: curl and tar are required for remote installation." >&2
        exit 1
    fi
    echo "Downloading $REPO_SLUG ($REPO_BRANCH)..."
    TMP_ROOT="$(mktemp -d)"
    trap 'rm -rf "$TMP_ROOT"' EXIT
    TAR_URL="https://github.com/$REPO_SLUG/archive/refs/heads/$REPO_BRANCH.tar.gz"
    curl -fsSL "$TAR_URL" | tar -xz -C "$TMP_ROOT"
    EXTRACTED="$(find "$TMP_ROOT" -mindepth 1 -maxdepth 1 -type d | head -n 1)"
    if [ -z "$EXTRACTED" ] || [ ! -f "$EXTRACTED/install.sh" ]; then
        echo "Error: Failed to extract archive from $TAR_URL" >&2
        exit 1
    fi
    bash "$EXTRACTED/install.sh" "$@"
    exit $?
fi

usage() {
    cat <<EOF
Usage: ./install.sh [--gnome | --kde | --all] [--uninstall]

Options:
  --gnome       Install/uninstall the GNOME Shell 45-48 extension
  --kde         Install/uninstall the KDE Plasma 6 Plasmoid
  --all         Target both GNOME and KDE
  --uninstall   Remove the installed extension/Plasmoid (keeps encrypted keyring secrets)

With no desktop flag, automatically detects GNOME vs KDE Plasma 6.
EOF
}

MODE=""
UNINSTALL=0

for arg in "$@"; do
    case "$arg" in
        --gnome) MODE="gnome" ;;
        --kde)   MODE="kde" ;;
        --all)   MODE="all" ;;
        --uninstall) UNINSTALL=1 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown option: $arg"; usage; exit 1 ;;
    esac
done

if [ -z "$MODE" ]; then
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
fi

uninstall_gnome() {
    local uuid="google-authenticator@asier"
    gnome-extensions disable "$uuid" 2>/dev/null || true
    gnome-extensions uninstall "$uuid" 2>/dev/null || rm -rf "$HOME/.local/share/gnome-shell/extensions/$uuid"
    echo "Uninstalled GNOME extension $uuid (your encrypted Keyring accounts were kept)."
}

uninstall_kde() {
    local plugin="org.asier.googleauthenticator"
    if command -v kpackagetool6 >/dev/null 2>&1; then
        kpackagetool6 -t Plasma/Applet -r "$plugin" 2>/dev/null || true
    fi
    rm -rf "${XDG_DATA_HOME:-$HOME/.local/share}/google-authenticator-kde"
    echo "Uninstalled KDE Plasmoid $plugin (your encrypted KWallet accounts were kept)."
}

if [ "$UNINSTALL" -eq 1 ]; then
    case "$MODE" in
        gnome) uninstall_gnome ;;
        kde)   uninstall_kde ;;
        all)   uninstall_gnome; uninstall_kde ;;
    esac
    exit 0
fi

case "$MODE" in
    gnome) bash "$REPO_DIR/gnome/install.sh" ;;
    kde)   bash "$REPO_DIR/kde/install.sh" ;;
    all)
        bash "$REPO_DIR/gnome/install.sh"
        bash "$REPO_DIR/kde/install.sh"
        ;;
esac

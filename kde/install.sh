#!/usr/bin/env bash
set -euo pipefail

KDE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$KDE_DIR/.." && pwd)"
PLUGIN_ID="org.asier.googleauthenticator"
INSTALL_BASE="${XDG_DATA_HOME:-$HOME/.local/share}/google-authenticator-kde"
VENV_DIR="$INSTALL_BASE/venv"
BIN_DIR="$INSTALL_BASE/bin"

echo "=== Installing Google Authenticator for KDE Plasma 6 ==="

if ! command -v kpackagetool6 >/dev/null 2>&1; then
    echo "Error: kpackagetool6 not found. Are you running KDE Plasma 6?"
    echo "On Fedora KDE, install plasma-workspace / kf6-kpackage if missing."
    exit 1
fi

echo "1. Installing shared backend & Qt6 helper into $INSTALL_BASE..."
mkdir -p "$INSTALL_BASE/shared" "$INSTALL_BASE/helper" "$BIN_DIR"
cp -f "$REPO_DIR/shared/otp_core.py" "$INSTALL_BASE/shared/otp_core.py"
cp -f "$REPO_DIR/shared/cli.py" "$INSTALL_BASE/shared/cli.py"
cp -f "$KDE_DIR/helper/gauth_helper_qt.py" "$INSTALL_BASE/helper/gauth_helper_qt.py"
chmod +x "$INSTALL_BASE/shared/cli.py" "$INSTALL_BASE/helper/gauth_helper_qt.py"

echo "2. Setting up isolated Python environment (zxing-cpp, segno, secretstorage, OpenCV, Qt6)..."
if [ ! -x "$VENV_DIR/bin/python" ]; then
    python3 -m venv --system-site-packages "$VENV_DIR"
fi

"$VENV_DIR/bin/pip" install --quiet --upgrade pip zxing-cpp segno secretstorage Pillow opencv-python-headless

# Use system PyQt6/PySide6 if available (matches KDE Breeze theme natively); otherwise install PyQt6
if ! "$VENV_DIR/bin/python" -c "import PyQt6" 2>/dev/null && ! "$VENV_DIR/bin/python" -c "import PySide6" 2>/dev/null; then
    echo "   Installing PyQt6 into local venv (tip: 'sudo dnf install python3-pyqt6' uses native Breeze Qt6)..."
    "$VENV_DIR/bin/pip" install --quiet PyQt6
fi

cat > "$BIN_DIR/gauth-cli" <<EOF
#!/usr/bin/env bash
exec "$VENV_DIR/bin/python" "$INSTALL_BASE/shared/cli.py" "\$@"
EOF

cat > "$BIN_DIR/gauth-helper" <<EOF
#!/usr/bin/env bash
exec "$VENV_DIR/bin/python" "$INSTALL_BASE/helper/gauth_helper_qt.py" "\$@"
EOF
chmod +x "$BIN_DIR/gauth-cli" "$BIN_DIR/gauth-helper"

echo "3. Installing KDE Plasma 6 Plasmoid ($PLUGIN_ID)..."
if kpackagetool6 -t Plasma/Applet -s "$PLUGIN_ID" >/dev/null 2>&1; then
    kpackagetool6 -t Plasma/Applet -u "$KDE_DIR/plasmoid"
else
    kpackagetool6 -t Plasma/Applet -i "$KDE_DIR/plasmoid"
fi

echo ""
echo "Installed Google Authenticator Plasmoid ($PLUGIN_ID)!"
echo "How to add it in KDE Plasma 6:"
echo "  • Directly on your panel: Right-click panel → Add or Manage Widgets → Google Authenticator"
echo "  • Inside the System Tray: Right-click System Tray → Configure System Tray → Entries → Google Authenticator → Always shown"
echo ""
echo "Note: Make sure KWallet's FreeDesktop Secret Service API is enabled"
echo "(System Settings → KDE Wallet → Enable the KDE wallet subsystem)."

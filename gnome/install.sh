#!/usr/bin/env bash
set -euo pipefail

GNOME_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$GNOME_DIR/.." && pwd)"
UUID="google-authenticator@asier"
TARGET_DIR="$HOME/.local/share/gnome-shell/extensions/$UUID"

echo "=== Installing Google Authenticator for GNOME Shell ==="

if ! command -v gnome-extensions >/dev/null 2>&1; then
    echo "Error: gnome-extensions CLI not found. Are you running GNOME Shell 45+?"
    exit 1
fi

STAGE_DIR="$(mktemp -d)"
trap 'rm -rf "$STAGE_DIR"' EXIT

echo "1. Staging extension sources and shared backend..."
cp -a "$GNOME_DIR/metadata.json" "$GNOME_DIR/extension.js" "$GNOME_DIR/prefs.js" \
      "$GNOME_DIR/stylesheet.css" "$GNOME_DIR/lib" "$GNOME_DIR/ui" \
      "$GNOME_DIR/schemas" "$GNOME_DIR/helper" "$STAGE_DIR/"
mkdir -p "$STAGE_DIR/icons"
cp -a "$REPO_DIR/shared/icons/." "$STAGE_DIR/icons/"
cp -f "$REPO_DIR/shared/otp_core.py" "$STAGE_DIR/helper/otp_core.py"
chmod +x "$STAGE_DIR/helper/gauth_helper.py"

echo "2. Installing relocatable QR dependencies (zxing-cpp, segno)..."
mkdir -p "$STAGE_DIR/helper/vendor"
python3 -m pip install --quiet --target "$STAGE_DIR/helper/vendor" zxing-cpp segno

echo "3. Packing standard GNOME Shell extension bundle..."
BUNDLE_PATH="$STAGE_DIR/$UUID.shell-extension.zip"
gnome-extensions pack "$STAGE_DIR" \
    --force \
    --out-dir="$STAGE_DIR" \
    --schema="schemas/org.gnome.shell.extensions.google-authenticator.gschema.xml" \
    --extra-source="lib" \
    --extra-source="ui" \
    --extra-source="icons" \
    --extra-source="helper"

echo "4. Installing bundle via gnome-extensions install..."
if [ -L "$TARGET_DIR" ]; then
    rm -f "$TARGET_DIR"
fi
gnome-extensions install --force "$BUNDLE_PATH"

echo "5. Enabling extension..."
if ! gnome-extensions enable "$UUID" 2>/dev/null; then
    python3 - "$UUID" <<'PYEOF'
import ast, subprocess, sys
uuid = sys.argv[1]
raw = subprocess.check_output(['gsettings', 'get', 'org.gnome.shell', 'enabled-extensions'], text=True).strip()
exts = ast.literal_eval(raw) if raw.startswith('[') else []
if uuid not in exts:
    exts.append(uuid)
    subprocess.check_call(['gsettings', 'set', 'org.gnome.shell', 'enabled-extensions', repr(exts)])
    print(f"Queued {uuid} in org.gnome.shell enabled-extensions (will activate on next login).")
PYEOF
fi

echo ""
echo "Installed $UUID to $TARGET_DIR"
echo "Note: On GNOME Wayland, log out and log back in once if this is a fresh install or update."

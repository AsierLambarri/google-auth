# Google Authenticator for GNOME & KDE Plasma 6

A native Linux panel applet for **GNOME Shell (45–48)** and **KDE Plasma 6 (Fedora KDE, etc.)** modeled after the Google Authenticator mobile app—with encrypted **FreeDesktop Secret Service** storage (**GNOME Keyring** / **KWallet 6**), live webcam & screen-snip QR scanning, and full **`otpauth-migration://`** phone transfer support.

## Features

- **Google Authenticator Panel Dropdown / Popup:**
  - Live 6/8-digit **TOTP** & **HOTP** codes (`SHA1`, `SHA256`, `SHA512`), animated circular pie countdown timer (turns coral red in the final 5 seconds), instant search, click-to-copy with toast confirmation, privacy code-masking toggle, and inline `⋮` actions (**Show QR**, **Edit**, **Move Up/Down**, **Delete** with confirmation).
  - **Flexible placement:**
    - **GNOME Shell:** Choose **Top Bar** (1-click icon) or **Quick Settings** (inside the Wi-Fi / Volume menu, zero extra top-bar icon) live from Preferences or the `☰` menu drawer.
    - **KDE Plasma 6:** Place directly on any panel (1-click) **or** inside the **System Tray** (`Configure System Tray → Entries → Google Authenticator`).
  - **Zero idle CPU:** Countdown timer runs only while the popup is open.
- **Phone ↔ Laptop Sync (Google Authenticator Transfer):**
  - **Phone → Laptop:** Scan Google Authenticator's **Menu (`☰`) → Transfer accounts → Export accounts** QR code(s) with your webcam (handles multi-QR batches and automatic deduplication).
  - **Laptop → Phone:** Generate single `otpauth://` QR codes or multi-batch `otpauth-migration://` Transfer QR codes to scan with Google Authenticator on your phone.
  - **Screen Snip, Image Import & Setup Key:** Snip any 2FA QR code from your browser (GNOME Screenshot Portal / KDE Spectacle), import image files, or enter a Base32 setup key manually with live code preview.
- **Encrypted Storage:** Secrets are stored encrypted in your system's `org.freedesktop.secrets` service (**GNOME Keyring** on GNOME, **KWallet 6** on KDE)—never in plaintext files.

---

## Installation

### One-Line Install (Auto-detects GNOME vs KDE Plasma 6)

```bash
curl -fsSL https://raw.githubusercontent.com/AsierLambarri/google-auth/main/install.sh | bash
```

Pass flags if you want to target a specific desktop or uninstall:
```bash
# Force KDE Plasma 6 or GNOME explicitly:
curl -fsSL https://raw.githubusercontent.com/AsierLambarri/google-auth/main/install.sh | bash -s -- --kde
curl -fsSL https://raw.githubusercontent.com/AsierLambarri/google-auth/main/install.sh | bash -s -- --gnome

# Uninstall (keeps your encrypted keyring/KWallet accounts intact):
curl -fsSL https://raw.githubusercontent.com/AsierLambarri/google-auth/main/install.sh | bash -s -- --uninstall
```

Or install from a local git clone:
```bash
git clone https://github.com/AsierLambarri/google-auth.git
cd google-auth
./install.sh
```

### GNOME Shell (Ubuntu 24.04+, Fedora Workstation, Arch)
```bash
./install.sh --gnome
```
- Packs and installs a standard GNOME Shell extension bundle (`google-authenticator@asier`) via `gnome-extensions install`.
- On **GNOME Wayland**, log out and log back in once after installing or updating.
- Prerequisites (usually preinstalled on Ubuntu/Fedora GNOME): `python3`, `python3-pip`, `gjs`, `gir1.2-secret-1`, `gir1.2-gtk-4.0`, `gir1.2-adw-1`, `gstreamer1.0-plugins-good`.

### KDE Plasma 6 (Fedora KDE, Arch, Kubuntu 24.10+)
```bash
./install.sh --kde
```
- Installs the Plasma 6 Plasmoid (`org.asier.googleauthenticator`) via `kpackagetool6` and sets up an isolated Python venv (`~/.local/share/google-authenticator-kde/venv`) with `zxing-cpp`, `segno`, `secretstorage`, `Pillow`, `opencv-python-headless`, and `PyQt6`.
- **Optional (recommended on Fedora KDE for native Breeze styling):**
  ```bash
  sudo dnf install python3-pyqt6 spectacle
  ```
- **Adding the widget in Plasma 6:**
  - **Directly on panel:** Right-click panel → **Add or Manage Widgets** → **Google Authenticator**.
  - **Inside System Tray:** Right-click System Tray → **Configure System Tray** → **Entries** → **Google Authenticator** → **Always shown**.
- Make sure KDE Wallet is enabled (**System Settings → KDE Wallet → Enable the KDE wallet subsystem**).

---

## Syncing with Google Authenticator on Your Phone

1. **Phone → Laptop:**
   - Open **Authenticator** in your panel → **Scan QR** (or **Import from Phone**).
   - On your phone: **Google Authenticator → Menu (`☰`) → Transfer accounts → Export accounts → Next**.
   - Hold each QR code up to your webcam (multi-QR batches are tracked automatically), then click **Import**.
   - Once imported, all TOTP codes stay 100% in sync automatically every 30 seconds (offline, time-based). Re-exporting later automatically skips duplicates.
2. **Laptop → Phone:**
   - Single account: Click **`⋮` → QR** on an account and scan with Google Authenticator's **`+ → Scan a QR code`**.
   - Batch export: Click **Transfer QR** and scan via **Menu (`☰`) → Transfer accounts → Import accounts**.

---

## Repository Layout

```text
├── install.sh             # Auto-detects GNOME vs KDE Plasma 6
├── shared/
│   ├── otp_core.py        # Shared OTP, protobuf migration, QR & Secret Service core
│   ├── cli.py             # JSON CLI bridge for the KDE Plasma 6 Plasmoid
│   └── icons/             # Shared symbolic & multicolor SVG icons
├── gnome/                 # GNOME Shell 45–48 extension + GTK4/Libadwaita helper
├── kde/
│   ├── plasmoid/          # KDE Plasma 6 Plasmoid (QML + pure-JS RFC 4226/6238)
│   └── helper/            # Native Qt6 (PyQt6/PySide6) companion app
└── tests/                 # Automated tests for GJS, QML pure-JS OTP, and Python core
```

## Running Tests

```bash
gjs -m tests/test_gjs.mjs
gjs -m tests/test_kde_otp.mjs
python3 tests/test_python.py
```

## License

[MIT](LICENSE)

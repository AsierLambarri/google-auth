import Adw from 'gi://Adw';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Gtk from 'gi://Gtk';

import { ExtensionPreferences } from 'resource:///org/gnome/Shell/Extensions/js/extensions/prefs.js';

const DISPLAY_MODES = ['panel', 'quick-settings'];
const DISPLAY_MODE_LABELS = ['Top Bar', 'Quick Settings'];
const POSITIONS = ['left', 'center', 'right'];
const POSITION_LABELS = ['Left', 'Center', 'Right'];

export default class GoogleAuthenticatorPreferences extends ExtensionPreferences {
    fillPreferencesWindow(window) {
        const settings = this.getSettings();
        window.set_default_size(560, 580);

        const page = new Adw.PreferencesPage({
            title: 'General',
            icon_name: 'preferences-system-symbolic',
        });
        window.add(page);

        // Group 1: Appearance & Behavior
        const uiGroup = new Adw.PreferencesGroup({
            title: 'Dropdown & Panel',
            description: 'Customize how Authenticator appears and behaves in the GNOME top bar.',
        });
        page.add(uiGroup);

        const modeRow = new Adw.ComboRow({
            title: 'Display Location',
            subtitle: 'Show as a top bar icon (1-click) or inside the Quick Settings menu',
            model: Gtk.StringList.new(DISPLAY_MODE_LABELS),
        });
        const curMode = settings.get_string('display-mode');
        modeRow.selected = Math.max(0, DISPLAY_MODES.indexOf(curMode));
        uiGroup.add(modeRow);

        const posRow = new Adw.ComboRow({
            title: 'Top Bar Position',
            subtitle: 'Side of the top panel where the Authenticator icon is shown',
            model: Gtk.StringList.new(POSITION_LABELS),
        });
        const curPos = settings.get_string('panel-position');
        posRow.selected = Math.max(0, POSITIONS.indexOf(curPos));
        posRow.sensitive = curMode !== 'quick-settings';
        posRow.connect('notify::selected', row => {
            const val = POSITIONS[row.selected] || 'right';
            settings.set_string('panel-position', val);
        });
        modeRow.connect('notify::selected', row => {
            const val = DISPLAY_MODES[row.selected] || 'panel';
            settings.set_string('display-mode', val);
            posRow.sensitive = val === 'panel';
        });
        uiGroup.add(posRow);

        const iconsRow = new Adw.SwitchRow({
            title: 'Show Service Badges',
            subtitle: 'Display a colored initial icon next to each account',
        });
        settings.bind('show-issuer-icons', iconsRow, 'active', Gio.SettingsBindFlags.DEFAULT);
        uiGroup.add(iconsRow);

        const hideRow = new Adw.SwitchRow({
            title: 'Privacy Mode (Hide Codes)',
            subtitle: 'Mask codes as dots until clicked to copy and reveal',
        });
        settings.bind('hide-codes', hideRow, 'active', Gio.SettingsBindFlags.DEFAULT);
        uiGroup.add(hideRow);

        const closeRow = new Adw.SwitchRow({
            title: 'Close Dropdown After Copying',
            subtitle: 'Automatically dismiss the menu when clicking an account',
        });
        settings.bind('close-on-copy', closeRow, 'active', Gio.SettingsBindFlags.DEFAULT);
        uiGroup.add(closeRow);

        const toastRow = new Adw.SwitchRow({
            title: 'Show Copy Confirmation',
            subtitle: 'Display a brief confirmation message when copying a code',
        });
        settings.bind('notification-on-copy', toastRow, 'active', Gio.SettingsBindFlags.DEFAULT);
        uiGroup.add(toastRow);

        // Group 2: Phone Sync & Accounts
        const syncGroup = new Adw.PreferencesGroup({
            title: 'Google Authenticator Transfer & Accounts',
            description: 'Import accounts from your phone, scan QR codes on screen, or export QR codes back to your phone.',
        });
        page.add(syncGroup);

        const addHelperRow = (title, subtitle, buttonLabel, mode, suggested = false) => {
            const row = new Adw.ActionRow({ title, subtitle });
            const btn = new Gtk.Button({
                label: buttonLabel,
                valign: Gtk.Align.CENTER,
            });
            if (suggested)
                btn.add_css_class('suggested-action');
            btn.connect('clicked', () => this._launchHelper(mode));
            row.add_suffix(btn);
            row.activatable_widget = btn;
            syncGroup.add(row);
        };

        addHelperRow(
            'Import from Phone (Webcam QR)',
            'Scan Google Authenticator Export QR codes or any single 2FA QR',
            'Open Scanner',
            'webcam',
            true
        );
        addHelperRow(
            'Export Accounts to Phone',
            'Generate Google Authenticator Transfer QR codes to scan with your phone',
            'Export QR',
            'export'
        );
        addHelperRow(
            'Scan QR from Screen / Image',
            'Capture a QR code from your browser or open a saved image',
            'Import',
            'screen'
        );
        addHelperRow(
            'Enter a Setup Key',
            'Manually add an account secret or paste an otpauth:// URI',
            'Add Key',
            'manual'
        );
        addHelperRow(
            'Manage & Reorder Accounts',
            'Rename, reorder, inspect, or delete stored accounts',
            'Manage',
            'manage'
        );

        // Group 3: Security Info
        const secGroup = new Adw.PreferencesGroup({
            title: 'Storage & Security',
        });
        const secRow = new Adw.ActionRow({
            title: 'Encrypted in GNOME Keyring',
            subtitle: 'All 2FA secrets are stored encrypted in your system login keyring (libsecret) — never in plaintext files.',
        });
        secRow.add_prefix(new Gtk.Image({ icon_name: 'security-high-symbolic' }));
        secGroup.add(secRow);
        page.add(secGroup);
    }

    _launchHelper(mode) {
        const pythonBin = '/usr/bin/python3';
        const scriptPath = `${this.path}/helper/gauth_helper.py`;
        try {
            Gio.Subprocess.new([pythonBin, scriptPath, '--mode', mode], Gio.SubprocessFlags.NONE);
        } catch (err) {
            console.error('[GoogleAuthenticator] Failed to launch helper from prefs:', err);
        }
    }
}

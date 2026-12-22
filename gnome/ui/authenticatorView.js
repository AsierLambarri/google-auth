import GObject from 'gi://GObject';
import St from 'gi://St';
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import { loadAccounts, saveAccounts, watchVaultChanges } from '../lib/storage.js';
import { AccountRow } from './accountRow.js';

const TICK_INTERVAL_MS = 150;

function attachScrollChild(scrollView, child) {
    if (scrollView.set_child)
        scrollView.set_child(child);
    else
        scrollView.add_actor(child);
}

export const AuthenticatorView = GObject.registerClass(
class AuthenticatorView extends St.BoxLayout {
    _init({ extension, settings, compactMode = false, onCloseMenu, onAccountsChanged }) {
        super._init({
            vertical: true,
            style_class: compactMode ? 'gauth-container gauth-container-qs' : 'gauth-container',
            x_expand: true,
        });

        this._extension = extension;
        this._settings = settings;
        this._compactMode = compactMode;
        this._onCloseMenu = onCloseMenu;
        this._onAccountsChanged = onAccountsChanged;

        this._accounts = [];
        this._rows = [];
        this._searchQuery = '';
        this._activePanel = 'list'; // 'list' | 'drawer' | 'add'
        this._isOpen = false;
        this._tickId = 0;
        this._toastTimeoutId = 0;
        this._switchIdleId = 0;
        this._loading = false;
        this._destroyed = false;
        this._loadError = null;
        this._settingsSignalIds = [];

        this._buildHeader();
        this._buildNavDrawer();
        this._buildQuickAddPanel();
        this._buildSearchBar();
        this._buildListArea();
        this._buildFooter();
        this._connectSignals();

        this._reloadAccounts();
    }

    _buildHeader() {
        const header = new St.BoxLayout({
            style_class: 'gauth-header',
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
        });

        // Left: Hamburger menu (like Google Authenticator phone app)
        this._menuBtn = new St.Button({
            style_class: 'gauth-header-btn',
            can_focus: true,
            reactive: true,
            child: new St.Icon({
                icon_name: 'open-menu-symbolic',
                icon_size: 16,
            }),
        });
        this._menuBtn.connect('clicked', () => {
            this._setActivePanel(this._activePanel === 'drawer' ? 'list' : 'drawer');
        });
        header.add_child(this._menuBtn);

        // Center: Google Authenticator logo + title
        const brandBox = new St.BoxLayout({
            x_expand: true,
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.CENTER,
            style_class: 'gauth-brand-box',
        });

        const colorIconPath = `${this._extension.path}/icons/gauth-color.svg`;
        brandBox.add_child(new St.Icon({
            gicon: Gio.icon_new_for_string(colorIconPath),
            icon_size: 20,
            style_class: 'gauth-brand-icon',
        }));

        brandBox.add_child(new St.Label({
            text: 'Authenticator',
            style_class: 'gauth-brand-title',
            y_align: Clutter.ActorAlign.CENTER,
        }));

        header.add_child(brandBox);

        // Right: Privacy hide-codes toggle + Add (+) button
        this._privacyIcon = new St.Icon({
            icon_name: this._getPrivacyIconName(),
            icon_size: 15,
        });
        this._privacyBtn = new St.Button({
            style_class: 'gauth-header-btn',
            can_focus: true,
            reactive: true,
            child: this._privacyIcon,
        });
        this._privacyBtn.connect('clicked', () => {
            const cur = this._settings.get_boolean('hide-codes');
            this._settings.set_boolean('hide-codes', !cur);
        });
        header.add_child(this._privacyBtn);

        this._addBtn = new St.Button({
            style_class: 'gauth-header-btn gauth-add-fab-btn',
            can_focus: true,
            reactive: true,
            child: new St.Icon({
                icon_name: 'list-add-symbolic',
                icon_size: 16,
            }),
        });
        this._addBtn.connect('clicked', () => {
            this._setActivePanel(this._activePanel === 'add' ? 'list' : 'add');
        });
        header.add_child(this._addBtn);

        this.add_child(header);
    }

    _buildNavDrawer() {
        this._navDrawer = new St.BoxLayout({
            vertical: true,
            style_class: 'gauth-subpanel',
            x_expand: true,
            visible: false,
        });

        const sectionTitle = new St.Label({
            text: 'Transfer & Manage',
            style_class: 'gauth-subpanel-title',
        });
        this._navDrawer.add_child(sectionTitle);

        const nextMode = this._compactMode ? 'panel' : 'quick-settings';
        const switchTitle = this._compactMode ? 'Move to Top Bar' : 'Move to Quick Settings';
        const switchSubtitle = this._compactMode
            ? 'Show as a 1-click icon on the top panel'
            : 'Keep top bar clean inside the Wi-Fi system menu';

        const items = [
            {
                icon: 'camera-photo-symbolic',
                title: 'Import from phone (Transfer QR)',
                subtitle: 'Scan Google Authenticator export QR with webcam',
                action: () => this._launchHelper('webcam'),
            },
            {
                icon: 'view-grid-symbolic',
                title: 'Export accounts to phone',
                subtitle: 'Show Transfer QR codes for Google Authenticator',
                action: () => this._launchHelper('export'),
            },
            {
                icon: 'applets-screenshooter-symbolic',
                title: 'Scan QR from screen',
                subtitle: 'Capture a QR code anywhere on your desktop',
                action: () => this._launchHelper('screen'),
            },
            {
                icon: 'image-x-generic-symbolic',
                title: 'Import QR from image file',
                subtitle: 'Open a screenshot or photo of a QR code',
                action: () => this._launchHelper('image'),
            },
            {
                icon: 'document-edit-symbolic',
                title: 'Manage & reorder accounts',
                subtitle: 'Bulk edit, reorder, or inspect accounts',
                action: () => this._launchHelper('manage'),
            },
            {
                icon: 'view-dual-symbolic',
                title: switchTitle,
                subtitle: switchSubtitle,
                action: () => this._switchDisplayMode(nextMode),
            },
            {
                icon: 'emblem-system-symbolic',
                title: 'Extension preferences',
                subtitle: 'Display location, privacy mode, copy behavior',
                action: () => {
                    this._onCloseMenu?.();
                    this._extension.openPreferences();
                },
            },
        ];

        for (const item of items)
            this._navDrawer.add_child(this._createActionTile(item));

        this.add_child(this._navDrawer);
    }

    _switchDisplayMode(nextMode) {
        this._onCloseMenu?.();
        if (this._switchIdleId)
            GLib.source_remove(this._switchIdleId);
        const settings = this._settings;
        this._switchIdleId = GLib.idle_add(GLib.PRIORITY_DEFAULT, () => {
            this._switchIdleId = 0;
            settings.set_string('display-mode', nextMode);
            return GLib.SOURCE_REMOVE;
        });
    }

    _buildQuickAddPanel() {
        this._quickAddPanel = new St.BoxLayout({
            vertical: true,
            style_class: 'gauth-subpanel',
            x_expand: true,
            visible: false,
        });

        const title = new St.Label({
            text: 'Add Account',
            style_class: 'gauth-subpanel-title',
        });
        this._quickAddPanel.add_child(title);

        const items = [
            {
                icon: 'camera-photo-symbolic',
                title: 'Scan a QR code (Webcam)',
                subtitle: 'Single account or Google Authenticator Transfer QR',
                action: () => this._launchHelper('webcam'),
            },
            {
                icon: 'applets-screenshooter-symbolic',
                title: 'Scan QR from screen',
                subtitle: 'Snip a 2FA QR code from your browser',
                action: () => this._launchHelper('screen'),
            },
            {
                icon: 'image-x-generic-symbolic',
                title: 'Import QR from image',
                subtitle: 'Select one or more QR code images',
                action: () => this._launchHelper('image'),
            },
            {
                icon: 'dialog-password-symbolic',
                title: 'Enter a setup key',
                subtitle: 'Manual secret key or paste otpauth:// URI',
                action: () => this._launchHelper('manual'),
            },
        ];

        for (const item of items)
            this._quickAddPanel.add_child(this._createActionTile(item));

        this.add_child(this._quickAddPanel);
    }

    _createActionTile({ icon, title, subtitle, action }) {
        const btn = new St.Button({
            style_class: 'gauth-action-tile',
            x_expand: true,
            can_focus: true,
            reactive: true,
        });

        const row = new St.BoxLayout({
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
            style_class: 'gauth-action-tile-row',
        });

        const iconBg = new St.Bin({
            style_class: 'gauth-action-tile-icon-bg',
            y_align: Clutter.ActorAlign.CENTER,
            child: new St.Icon({
                icon_name: icon,
                icon_size: 16,
            }),
        });
        row.add_child(iconBg);

        const textCol = new St.BoxLayout({
            vertical: true,
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
        });
        textCol.add_child(new St.Label({
            text: title,
            style_class: 'gauth-action-tile-title',
        }));
        if (subtitle) {
            textCol.add_child(new St.Label({
                text: subtitle,
                style_class: 'gauth-action-tile-subtitle',
            }));
        }
        row.add_child(textCol);

        btn.set_child(row);
        btn.connect('clicked', () => {
            this._setActivePanel('list');
            action();
        });
        return btn;
    }

    _buildSearchBar() {
        this._searchContainer = new St.BoxLayout({
            style_class: 'gauth-search-container',
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
        });

        this._clearSearchIcon = new St.Icon({
            icon_name: 'edit-clear-symbolic',
            icon_size: 14,
            style_class: 'gauth-search-clear-icon',
            visible: false,
        });

        this._searchEntry = new St.Entry({
            style_class: 'gauth-search-entry',
            hint_text: 'Search accounts…',
            can_focus: true,
            x_expand: true,
            primary_icon: new St.Icon({
                icon_name: 'edit-find-symbolic',
                icon_size: 14,
                style_class: 'gauth-search-icon',
            }),
            secondary_icon: this._clearSearchIcon,
        });

        this._searchEntry.clutter_text.connect('text-changed', () => {
            this._searchQuery = this._searchEntry.get_text().trim().toLowerCase();
            this._clearSearchIcon.visible = Boolean(this._searchQuery);
            this._rebuildAccountRows();
        });

        this._searchEntry.connect('secondary-icon-clicked', () => {
            if (this._searchEntry.get_text())
                this._searchEntry.set_text('');
        });

        this._searchContainer.add_child(this._searchEntry);
        this.add_child(this._searchContainer);
    }

    _buildListArea() {
        this._listWrapper = new St.BoxLayout({
            vertical: true,
            x_expand: true,
        });

        this._scrollView = new St.ScrollView({
            style_class: this._compactMode ? 'gauth-scroll-view gauth-scroll-view-qs' : 'gauth-scroll-view',
            hscrollbar_policy: St.PolicyType.NEVER,
            vscrollbar_policy: St.PolicyType.AUTOMATIC,
            overlay_scrollbars: true,
            x_expand: true,
        });

        this._accountsBox = new St.BoxLayout({
            vertical: true,
            style_class: 'gauth-accounts-list',
            x_expand: true,
        });
        attachScrollChild(this._scrollView, this._accountsBox);

        this._listWrapper.add_child(this._scrollView);
        this.add_child(this._listWrapper);
    }

    _buildFooter() {
        this._toastLabel = new St.Label({
            text: '',
            style_class: 'gauth-toast',
            x_expand: true,
            visible: false,
        });
        this.add_child(this._toastLabel);

        const footer = new St.BoxLayout({
            style_class: 'gauth-footer',
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
        });

        this._statusLabel = new St.Label({
            text: '0 accounts',
            style_class: 'gauth-footer-status',
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
        });
        footer.add_child(this._statusLabel);

        const transferBtn = new St.Button({
            style_class: 'gauth-footer-btn',
            can_focus: true,
            reactive: true,
            child: this._makeIconLabel('view-grid-symbolic', 'Transfer QR'),
        });
        transferBtn.connect('clicked', () => this._launchHelper('export'));
        footer.add_child(transferBtn);

        const scanBtn = new St.Button({
            style_class: 'gauth-footer-btn gauth-footer-primary-btn',
            can_focus: true,
            reactive: true,
            child: this._makeIconLabel('camera-photo-symbolic', 'Scan QR'),
        });
        scanBtn.connect('clicked', () => this._launchHelper('webcam'));
        footer.add_child(scanBtn);

        this.add_child(footer);
    }

    _makeIconLabel(iconName, text) {
        const box = new St.BoxLayout({
            y_align: Clutter.ActorAlign.CENTER,
            style_class: 'gauth-footer-btn-inner',
        });
        box.add_child(new St.Icon({
            icon_name: iconName,
            icon_size: 13,
        }));
        box.add_child(new St.Label({
            text,
            y_align: Clutter.ActorAlign.CENTER,
        }));
        return box;
    }

    _connectSignals() {
        this._unwatchVault = watchVaultChanges(() => {
            this._reloadAccounts({ showSyncToast: true });
        });

        const watchKey = (key, cb) => {
            const id = this._settings.connect(`changed::${key}`, cb);
            this._settingsSignalIds.push(id);
        };

        watchKey('hide-codes', () => {
            const hidden = this._settings.get_boolean('hide-codes');
            this._privacyIcon.icon_name = this._getPrivacyIconName();
            for (const row of this._rows)
                row.setHideCodes(hidden);
        });

        watchKey('show-issuer-icons', () => {
            this._rebuildAccountRows();
        });
    }

    _getPrivacyIconName() {
        return this._settings.get_boolean('hide-codes')
            ? 'view-conceal-symbolic'
            : 'view-reveal-symbolic';
    }

    onMenuOpen() {
        this._isOpen = true;
        this._setActivePanel('list');
        this._tickAll(true);
        this._startTicker();
    }

    onMenuClose() {
        this._isOpen = false;
        this._stopTicker();
        if (this._searchEntry.get_text())
            this._searchEntry.set_text('');
    }

    _setActivePanel(panel) {
        this._activePanel = panel;
        this._navDrawer.visible = panel === 'drawer';
        this._quickAddPanel.visible = panel === 'add';
        this._searchContainer.visible = panel === 'list' && this._accounts.length > 0;
        this._listWrapper.visible = panel === 'list';

        if (panel === 'drawer')
            this._menuBtn.add_style_class_name('gauth-header-btn-active');
        else
            this._menuBtn.remove_style_class_name('gauth-header-btn-active');

        if (panel === 'add')
            this._addBtn.add_style_class_name('gauth-header-btn-active');
        else
            this._addBtn.remove_style_class_name('gauth-header-btn-active');
    }

    async _reloadAccounts({ showSyncToast = false } = {}) {
        if (this._loading || this._destroyed)
            return;
        this._loading = true;
        this._loadError = null;
        try {
            const prevCount = this._accounts.length;
            const loaded = await loadAccounts();
            if (this._destroyed)
                return;
            this._accounts = loaded;
            this._rebuildAccountRows();
            this._onAccountsChanged?.(this._accounts.length);
            if (showSyncToast && this._isOpen) {
                const diff = this._accounts.length - prevCount;
                if (diff > 0)
                    this._showToast(`Imported ${diff} account${diff === 1 ? '' : 's'}`);
                else
                    this._showToast('Accounts updated');
            }
        } catch (err) {
            if (this._destroyed)
                return;
            console.error('[GoogleAuthenticator] Failed to load accounts:', err);
            this._loadError = err?.message || 'Unable to access GNOME Keyring';
            this._rebuildAccountRows();
            this._onAccountsChanged?.(0);
        } finally {
            this._loading = false;
        }
    }

    _rebuildAccountRows() {
        if (this._destroyed)
            return;
        this._accountsBox.destroy_all_children();
        this._rows = [];

        const total = this._accounts.length;
        this._statusLabel.text = total === 1 ? '1 account' : `${total} accounts`;
        this._searchContainer.visible = this._activePanel === 'list' && total > 0;

        if (this._loadError) {
            const errBox = new St.BoxLayout({
                vertical: true,
                style_class: 'gauth-empty-state',
                x_expand: true,
            });
            errBox.add_child(new St.Label({
                text: 'Could not read GNOME Keyring',
                style_class: 'gauth-empty-title',
            }));
            errBox.add_child(new St.Label({
                text: this._loadError,
                style_class: 'gauth-empty-subtitle',
            }));
            const retryBtn = new St.Button({
                label: 'Retry',
                style_class: 'gauth-primary-cta-btn',
                can_focus: true,
            });
            retryBtn.connect('clicked', () => this._reloadAccounts());
            errBox.add_child(retryBtn);
            this._accountsBox.add_child(errBox);
            return;
        }

        if (total === 0) {
            this._buildEmptyState();
            return;
        }

        const q = this._searchQuery;
        const filtered = q
            ? this._accounts.filter(acc =>
                (acc.issuer || '').toLowerCase().includes(q) ||
                (acc.name || '').toLowerCase().includes(q)
            )
            : this._accounts;

        if (filtered.length === 0) {
            const noMatch = new St.BoxLayout({
                vertical: true,
                style_class: 'gauth-empty-state',
                x_expand: true,
            });
            noMatch.add_child(new St.Label({
                text: `No accounts matching "${this._searchEntry.get_text()}"`,
                style_class: 'gauth-empty-subtitle',
            }));
            this._accountsBox.add_child(noMatch);
            return;
        }

        const hideCodes = this._settings.get_boolean('hide-codes');
        const showIssuerIcons = this._settings.get_boolean('show-issuer-icons');

        for (const acc of filtered) {
            const row = new AccountRow(acc, {
                hideCodes,
                showIssuerIcons,
                onCopy: (account, code) => this._copyCode(account, code),
                onIncrementHotp: account => this._incrementHotp(account),
                onShowQr: account => this._launchHelper('export', account.id),
                onEdit: account => this._launchHelper('edit', account.id),
                onMove: (account, delta) => this._moveAccount(account, delta),
                onDelete: account => this._deleteAccount(account),
            });
            this._rows.push(row);
            this._accountsBox.add_child(row);
        }

        this._tickAll(true);
    }

    _buildEmptyState() {
        const empty = new St.BoxLayout({
            vertical: true,
            style_class: 'gauth-empty-state',
            x_expand: true,
            x_align: Clutter.ActorAlign.CENTER,
        });

        const iconPath = `${this._extension.path}/icons/gauth-color.svg`;
        empty.add_child(new St.Icon({
            gicon: Gio.icon_new_for_string(iconPath),
            icon_size: 44,
            style_class: 'gauth-empty-icon',
            x_align: Clutter.ActorAlign.CENTER,
        }));

        empty.add_child(new St.Label({
            text: 'Link Google Authenticator',
            style_class: 'gauth-empty-title',
            x_align: Clutter.ActorAlign.CENTER,
        }));

        const desc = new St.Label({
            text: 'On your phone, open Google Authenticator → Menu → Transfer accounts → Export accounts, then scan the QR code here.',
            style_class: 'gauth-empty-subtitle',
        });
        desc.clutter_text.set_line_wrap(true);
        empty.add_child(desc);

        const primaryBtn = new St.Button({
            label: 'Import from Phone (Webcam QR)',
            style_class: 'gauth-primary-cta-btn',
            x_expand: true,
            can_focus: true,
        });
        primaryBtn.connect('clicked', () => this._launchHelper('webcam'));
        empty.add_child(primaryBtn);

        const secondaryRow = new St.BoxLayout({
            x_expand: true,
            style_class: 'gauth-empty-secondary-row',
        });

        const screenBtn = new St.Button({
            label: 'Scan Screen',
            style_class: 'gauth-secondary-cta-btn',
            x_expand: true,
            can_focus: true,
        });
        screenBtn.connect('clicked', () => this._launchHelper('screen'));

        const manualBtn = new St.Button({
            label: 'Setup Key',
            style_class: 'gauth-secondary-cta-btn',
            x_expand: true,
            can_focus: true,
        });
        manualBtn.connect('clicked', () => this._launchHelper('manual'));

        secondaryRow.add_child(screenBtn);
        secondaryRow.add_child(manualBtn);
        empty.add_child(secondaryRow);

        this._accountsBox.add_child(empty);
    }

    _copyCode(account, code) {
        if (!code)
            return;
        St.Clipboard.get_default().set_text(St.ClipboardType.CLIPBOARD, code);

        if (this._settings.get_boolean('notification-on-copy')) {
            const label = account.issuer || account.name;
            this._showToast(`Copied code for ${label}`);
        }

        if (this._settings.get_boolean('close-on-copy'))
            this._onCloseMenu?.();
    }

    async _incrementHotp(account) {
        const idx = this._accounts.findIndex(a => a.id === account.id);
        if (idx === -1)
            return;
        this._accounts[idx] = {
            ...this._accounts[idx],
            counter: (this._accounts[idx].counter ?? 0) + 1,
        };
        try {
            await saveAccounts(this._accounts, { touchMarker: false });
            if (this._destroyed)
                return;
            this._rebuildAccountRows();
            this._showToast(`Generated next code for ${account.issuer || account.name}`);
        } catch (err) {
            if (this._destroyed)
                return;
            console.error('[GoogleAuthenticator] Failed to save HOTP counter:', err);
            this._showToast('Failed to save counter to Keyring');
        }
    }

    async _moveAccount(account, delta) {
        const idx = this._accounts.findIndex(a => a.id === account.id);
        const target = idx + delta;
        if (idx === -1 || target < 0 || target >= this._accounts.length)
            return;
        const copy = [...this._accounts];
        const [moved] = copy.splice(idx, 1);
        copy.splice(target, 0, moved);
        this._accounts = copy;
        try {
            await saveAccounts(this._accounts, { touchMarker: false });
            if (this._destroyed)
                return;
            this._rebuildAccountRows();
        } catch (err) {
            console.error('[GoogleAuthenticator] Failed to reorder accounts:', err);
        }
    }

    async _deleteAccount(account) {
        const label = account.issuer || account.name;
        this._accounts = this._accounts.filter(a => a.id !== account.id);
        try {
            await saveAccounts(this._accounts, { touchMarker: false });
            if (this._destroyed)
                return;
            this._rebuildAccountRows();
            this._onAccountsChanged?.(this._accounts.length);
            this._showToast(`Removed ${label}`);
        } catch (err) {
            if (this._destroyed)
                return;
            console.error('[GoogleAuthenticator] Failed to delete account:', err);
            this._showToast('Failed to delete account');
        }
    }

    _launchHelper(mode, accountId = null) {
        this._onCloseMenu?.();
        const pythonBin = '/usr/bin/python3';
        const scriptPath = `${this._extension.path}/helper/gauth_helper.py`;

        const argv = [pythonBin, scriptPath, '--mode', mode];
        if (accountId)
            argv.push('--id', String(accountId));

        try {
            Gio.Subprocess.new(argv, Gio.SubprocessFlags.NONE);
        } catch (err) {
            console.error('[GoogleAuthenticator] Failed to launch helper:', err);
            Main.notifyError('Google Authenticator', `Could not open helper window: ${err.message}`);
        }
    }

    _showToast(message) {
        if (this._destroyed)
            return;
        this._toastLabel.text = message;
        this._toastLabel.visible = true;
        if (this._toastTimeoutId)
            GLib.source_remove(this._toastTimeoutId);
        this._toastTimeoutId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 2200, () => {
            this._toastTimeoutId = 0;
            this._toastLabel.visible = false;
            return GLib.SOURCE_REMOVE;
        });
    }

    _tickAll(force = false) {
        const nowMs = Date.now();
        for (const row of this._rows)
            row.refresh(nowMs, force);
    }

    _startTicker() {
        if (this._tickId)
            return;
        this._tickId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, TICK_INTERVAL_MS, () => {
            if (!this._isOpen) {
                this._tickId = 0;
                return GLib.SOURCE_REMOVE;
            }
            this._tickAll(false);
            return GLib.SOURCE_CONTINUE;
        });
    }

    _stopTicker() {
        if (this._tickId) {
            GLib.source_remove(this._tickId);
            this._tickId = 0;
        }
    }

    vfunc_destroy() {
        this._destroyed = true;
        this._stopTicker();
        if (this._toastTimeoutId) {
            GLib.source_remove(this._toastTimeoutId);
            this._toastTimeoutId = 0;
        }
        if (this._switchIdleId) {
            GLib.source_remove(this._switchIdleId);
            this._switchIdleId = 0;
        }
        if (this._unwatchVault) {
            this._unwatchVault();
            this._unwatchVault = null;
        }
        for (const id of this._settingsSignalIds)
            this._settings.disconnect(id);
        this._settingsSignalIds = [];
        super.vfunc_destroy();
    }
});

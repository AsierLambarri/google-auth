import GObject from 'gi://GObject';
import St from 'gi://St';
import Gio from 'gi://Gio';

import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import * as QuickSettings from 'resource:///org/gnome/shell/ui/quickSettings.js';

import { AuthenticatorView } from './ui/authenticatorView.js';

const AuthenticatorPanelIndicator = GObject.registerClass(
class AuthenticatorPanelIndicator extends PanelMenu.Button {
    _init(extension, settings) {
        super._init(0.5, 'Google Authenticator', false);

        const iconPath = `${extension.path}/icons/gauth-symbolic.svg`;
        this._panelIcon = new St.Icon({
            gicon: Gio.icon_new_for_string(iconPath),
            style_class: 'system-status-icon gauth-panel-icon',
        });
        this.add_child(this._panelIcon);

        this.menu.box.add_style_class_name('gauth-popup-menu');

        const rootItem = new PopupMenu.PopupBaseMenuItem({
            reactive: false,
            can_focus: false,
            style_class: 'gauth-root-menu-item',
        });

        this._view = new AuthenticatorView({
            extension,
            settings,
            compactMode: false,
            onCloseMenu: () => this.menu.close(),
        });
        rootItem.add_child(this._view);
        this.menu.addMenuItem(rootItem);

        this._openStateId = this.menu.connect('open-state-changed', (_menu, isOpen) => {
            if (isOpen)
                this._view.onMenuOpen();
            else
                this._view.onMenuClose();
        });
    }

    destroy() {
        if (this._openStateId) {
            this.menu.disconnect(this._openStateId);
            this._openStateId = 0;
        }
        this._view = null;
        super.destroy();
    }
});

const AuthenticatorQuickToggle = GObject.registerClass(
class AuthenticatorQuickToggle extends QuickSettings.QuickMenuToggle {
    _init(extension, settings) {
        const iconPath = `${extension.path}/icons/gauth-symbolic.svg`;
        super._init({
            title: 'Authenticator',
            subtitle: '2FA codes',
            gicon: Gio.icon_new_for_string(iconPath),
            toggleMode: false,
        });

        this._destroyed = false;
        this.menu.box.add_style_class_name('gauth-qs-menu');

        const rootItem = new PopupMenu.PopupBaseMenuItem({
            reactive: false,
            can_focus: false,
            style_class: 'gauth-root-menu-item',
        });

        this._view = new AuthenticatorView({
            extension,
            settings,
            compactMode: true,
            onCloseMenu: () => {
                this.menu.close();
                Main.panel.statusArea.quickSettings?.menu?.close();
            },
            onAccountsChanged: count => {
                if (this._destroyed)
                    return;
                if (count === 0)
                    this.subtitle = 'No accounts';
                else if (count === 1)
                    this.subtitle = '1 account';
                else
                    this.subtitle = `${count} accounts`;
            },
        });
        rootItem.add_child(this._view);
        this.menu.addMenuItem(rootItem);

        // Clicking the main pill body opens/closes the codes submenu directly
        this._clickedId = this.connect('clicked', () => {
            if (this.menu.isOpen)
                this.menu.close();
            else
                this.menu.open();
        });

        this._openStateId = this.menu.connect('open-state-changed', (_menu, isOpen) => {
            if (isOpen)
                this._view.onMenuOpen();
            else
                this._view.onMenuClose();
        });

        // Belt-and-suspenders: ensure ticker stops if the outer Quick Settings menu closes
        const qsMenu = Main.panel.statusArea.quickSettings?.menu;
        this._qsMenu = qsMenu || null;
        this._qsOpenStateId = qsMenu
            ? qsMenu.connect('open-state-changed', (_m, isOpen) => {
                if (!isOpen)
                    this._view?.onMenuClose();
            })
            : 0;
    }

    vfunc_destroy() {
        this._destroyed = true;
        if (this._clickedId) {
            this.disconnect(this._clickedId);
            this._clickedId = 0;
        }
        if (this._openStateId) {
            this.menu.disconnect(this._openStateId);
            this._openStateId = 0;
        }
        if (this._qsMenu && this._qsOpenStateId) {
            this._qsMenu.disconnect(this._qsOpenStateId);
            this._qsOpenStateId = 0;
        }
        this._qsMenu = null;
        this._view = null;
        super.vfunc_destroy();
    }
});

const AuthenticatorQuickIndicator = GObject.registerClass(
class AuthenticatorQuickIndicator extends QuickSettings.SystemIndicator {
    _init(extension, settings) {
        super._init();
        // Keep the top bar completely clean in Quick Settings mode
        this.visible = false;

        this._toggle = new AuthenticatorQuickToggle(extension, settings);
        this.quickSettingsItems.push(this._toggle);
    }

    vfunc_destroy() {
        this.quickSettingsItems.forEach(item => item.destroy());
        this.quickSettingsItems = [];
        this._toggle = null;
        super.vfunc_destroy();
    }
});

export default class GoogleAuthenticatorExtension extends Extension {
    enable() {
        this._settings = this.getSettings();
        this._panelIndicator = null;
        this._quickIndicator = null;

        this._modeSignalId = this._settings.connect('changed::display-mode', () => {
            this._mountHost();
        });
        this._positionSignalId = this._settings.connect('changed::panel-position', () => {
            if ((this._settings.get_string('display-mode') || 'panel') === 'panel')
                this._mountHost();
        });

        this._mountHost();
    }

    _unmountHost() {
        if (this._panelIndicator) {
            this._panelIndicator.destroy();
            this._panelIndicator = null;
        }
        if (this._quickIndicator) {
            this._quickIndicator.destroy();
            this._quickIndicator = null;
        }
    }

    _mountHost() {
        this._unmountHost();

        const mode = this._settings.get_string('display-mode') || 'panel';
        if (mode === 'quick-settings') {
            this._quickIndicator = new AuthenticatorQuickIndicator(this, this._settings);
            Main.panel.statusArea.quickSettings.addExternalIndicator(this._quickIndicator);
        } else {
            this._panelIndicator = new AuthenticatorPanelIndicator(this, this._settings);
            const pos = this._settings.get_string('panel-position') || 'right';
            const boxName = ['left', 'center', 'right'].includes(pos) ? pos : 'right';
            Main.panel.addToStatusArea(this.uuid, this._panelIndicator, 1, boxName);
        }
    }

    disable() {
        if (this._modeSignalId) {
            this._settings.disconnect(this._modeSignalId);
            this._modeSignalId = 0;
        }
        if (this._positionSignalId) {
            this._settings.disconnect(this._positionSignalId);
            this._positionSignalId = 0;
        }
        this._unmountHost();
        this._settings = null;
    }
}

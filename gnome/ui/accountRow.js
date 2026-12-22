import GObject from 'gi://GObject';
import St from 'gi://St';
import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Pango from 'gi://Pango';

import { formatCode, generateAccountCode, getTotpTiming } from '../lib/otp.js';
import { PieTimer } from './pieTimer.js';

const AVATAR_COLORS = [
    '#4285f4', // Google Blue
    '#ea4335', // Google Red
    '#fbbc04', // Google Yellow
    '#34a853', // Google Green
    '#a142f4', // Purple
    '#24c1e0', // Cyan
    '#fa7b17', // Orange
    '#f538a0', // Pink
];

function colorForLabel(text) {
    let hash = 0;
    const str = String(text || 'A');
    for (let i = 0; i < str.length; i++)
        hash = ((hash << 5) - hash) + str.charCodeAt(i);
    return AVATAR_COLORS[Math.abs(hash) % AVATAR_COLORS.length];
}

export const AccountRow = GObject.registerClass(
class AccountRow extends St.BoxLayout {
    _init(account, options) {
        super._init({
            vertical: true,
            style_class: 'gauth-account-row',
            x_expand: true,
        });

        this.account = account;
        this._options = options;
        this._hideCodes = Boolean(options.hideCodes);
        this._temporarilyRevealed = false;
        this._actionsOpen = false;
        this._confirmDelete = false;
        this._copiedTimeoutId = 0;
        this._revealTimeoutId = 0;
        this._currentCode = '';
        this._lastCounter = -1;

        this._buildUI();
        this.refresh(Date.now(), true);
    }

    _buildUI() {
        // Clickable main card area
        this._cardButton = new St.Button({
            style_class: 'gauth-account-card',
            x_expand: true,
            reactive: true,
            can_focus: true,
            track_hover: true,
        });
        this._cardButton.connect('clicked', () => this._handleCardClick());

        const cardInner = new St.BoxLayout({
            vertical: true,
            x_expand: true,
            style_class: 'gauth-account-card-inner',
        });

        // Header line: optional avatar + Issuer (account) + action menu button
        const topRow = new St.BoxLayout({
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
            style_class: 'gauth-account-top-row',
        });

        if (this._options.showIssuerIcons) {
            const labelSource = this.account.issuer || this.account.name || '?';
            const initial = labelSource.trim().charAt(0).toUpperCase() || '?';
            const avatarColor = colorForLabel(labelSource);
            const avatar = new St.Bin({
                style_class: 'gauth-avatar',
                style: `background-color: ${avatarColor};`,
                y_align: Clutter.ActorAlign.CENTER,
                x_align: Clutter.ActorAlign.CENTER,
                child: new St.Label({
                    text: initial,
                    style_class: 'gauth-avatar-text',
                    x_align: Clutter.ActorAlign.CENTER,
                    y_align: Clutter.ActorAlign.CENTER,
                }),
            });
            topRow.add_child(avatar);
        }

        const titleBox = new St.BoxLayout({
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
            style_class: 'gauth-account-title-box',
        });

        const hasIssuer = Boolean(this.account.issuer);
        const primaryText = hasIssuer ? this.account.issuer : this.account.name;
        const secondaryText = hasIssuer && this.account.name ? ` (${this.account.name})` : '';

        const primaryLabel = new St.Label({
            text: primaryText,
            style_class: 'gauth-account-issuer',
            y_align: Clutter.ActorAlign.CENTER,
        });
        primaryLabel.clutter_text.set_ellipsize(Pango.EllipsizeMode.END);
        titleBox.add_child(primaryLabel);

        if (secondaryText) {
            const secondaryLabel = new St.Label({
                text: secondaryText,
                style_class: 'gauth-account-name',
                x_expand: true,
                y_align: Clutter.ActorAlign.CENTER,
            });
            secondaryLabel.clutter_text.set_ellipsize(Pango.EllipsizeMode.END);
            titleBox.add_child(secondaryLabel);
        } else {
            primaryLabel.x_expand = true;
        }

        topRow.add_child(titleBox);

        // "Copied" inline badge (hidden by default)
        this._copiedBadge = new St.Label({
            text: 'Copied',
            style_class: 'gauth-copied-badge',
            y_align: Clutter.ActorAlign.CENTER,
            visible: false,
        });
        topRow.add_child(this._copiedBadge);

        // Row menu button (⋮)
        this._moreBtn = new St.Button({
            style_class: 'gauth-row-icon-btn',
            can_focus: true,
            reactive: true,
            y_align: Clutter.ActorAlign.CENTER,
            child: new St.Icon({
                icon_name: 'view-more-symbolic',
                icon_size: 14,
            }),
        });
        this._moreBtn.connect('clicked', () => {
            this._toggleActionsDrawer();
            return Clutter.EVENT_STOP;
        });

        // Wrap topRow + moreBtn cleanly so clicking moreBtn doesn't trigger card click
        const headerWrapper = new St.BoxLayout({
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
            style_class: 'gauth-account-header-wrapper',
        });
        headerWrapper.add_child(this._cardButton);

        // Code + Timer/Refresh row inside card
        const bottomRow = new St.BoxLayout({
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
            style_class: 'gauth-account-code-row',
        });

        this._codeLabel = new St.Label({
            text: '--- ---',
            style_class: 'gauth-code-label',
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
        });
        bottomRow.add_child(this._codeLabel);

        if (this.account.type === 'totp') {
            this._pieTimer = new PieTimer(24);
            bottomRow.add_child(this._pieTimer);
        } else {
            this._hotpBadge = new St.Label({
                text: 'HOTP',
                style_class: 'gauth-hotp-tag',
                y_align: Clutter.ActorAlign.CENTER,
            });
            bottomRow.add_child(this._hotpBadge);
        }

        cardInner.add_child(topRow);
        cardInner.add_child(bottomRow);
        this._cardButton.set_child(cardInner);

        // Right-side column outside cardButton for row-specific non-copy actions (HOTP refresh + ⋮ menu)
        const sideControls = new St.BoxLayout({
            vertical: true,
            y_align: Clutter.ActorAlign.CENTER,
            style_class: 'gauth-row-side-controls',
        });
        sideControls.add_child(this._moreBtn);

        if (this.account.type === 'hotp') {
            this._refreshBtn = new St.Button({
                style_class: 'gauth-hotp-refresh-btn',
                can_focus: true,
                reactive: true,
                y_align: Clutter.ActorAlign.CENTER,
                child: new St.Icon({
                    icon_name: 'view-refresh-symbolic',
                    icon_size: 16,
                }),
            });
            this._refreshBtn.connect('clicked', () => {
                this._options.onIncrementHotp?.(this.account);
            });
            sideControls.add_child(this._refreshBtn);
        }

        headerWrapper.add_child(sideControls);
        this.add_child(headerWrapper);

        // Inline expandable action bar (Show QR / Edit / Move Up / Move Down / Delete)
        this._actionsDrawer = new St.BoxLayout({
            x_expand: true,
            style_class: 'gauth-row-actions-drawer',
            visible: false,
        });
        this._buildActionsDrawer();
        this.add_child(this._actionsDrawer);
    }

    _buildActionsDrawer() {
        this._actionsDrawer.destroy_all_children();

        if (this._confirmDelete) {
            const prompt = new St.Label({
                text: 'Delete account?',
                style_class: 'gauth-delete-prompt',
                x_expand: true,
                y_align: Clutter.ActorAlign.CENTER,
            });
            const cancelBtn = new St.Button({
                label: 'Cancel',
                style_class: 'gauth-drawer-pill-btn',
                can_focus: true,
            });
            cancelBtn.connect('clicked', () => {
                this._confirmDelete = false;
                this._buildActionsDrawer();
            });
            const confirmBtn = new St.Button({
                label: 'Delete',
                style_class: 'gauth-drawer-pill-btn gauth-danger-btn',
                can_focus: true,
            });
            confirmBtn.connect('clicked', () => {
                this._options.onDelete?.(this.account);
            });
            this._actionsDrawer.add_child(prompt);
            this._actionsDrawer.add_child(cancelBtn);
            this._actionsDrawer.add_child(confirmBtn);
            return;
        }

        const makeActionBtn = (label, iconName, extraClass, callback) => {
            const box = new St.BoxLayout({
                y_align: Clutter.ActorAlign.CENTER,
                style_class: 'gauth-drawer-btn-inner',
            });
            if (iconName) {
                box.add_child(new St.Icon({
                    icon_name: iconName,
                    icon_size: 13,
                }));
            }
            if (label) {
                box.add_child(new St.Label({
                    text: label,
                    y_align: Clutter.ActorAlign.CENTER,
                }));
            }
            const btn = new St.Button({
                style_class: `gauth-drawer-pill-btn ${extraClass || ''}`.trim(),
                can_focus: true,
                child: box,
            });
            btn.connect('clicked', callback);
            return btn;
        };

        this._actionsDrawer.add_child(makeActionBtn('QR', 'view-grid-symbolic', '', () => {
            this._toggleActionsDrawer(false);
            this._options.onShowQr?.(this.account);
        }));
        this._actionsDrawer.add_child(makeActionBtn('Edit', 'document-edit-symbolic', '', () => {
            this._toggleActionsDrawer(false);
            this._options.onEdit?.(this.account);
        }));
        this._actionsDrawer.add_child(makeActionBtn('', 'go-up-symbolic', '', () => {
            this._options.onMove?.(this.account, -1);
        }));
        this._actionsDrawer.add_child(makeActionBtn('', 'go-down-symbolic', '', () => {
            this._options.onMove?.(this.account, 1);
        }));

        const spacer = new St.Widget({ x_expand: true });
        this._actionsDrawer.add_child(spacer);

        this._actionsDrawer.add_child(makeActionBtn('', 'user-trash-symbolic', 'gauth-danger-icon-btn', () => {
            this._confirmDelete = true;
            this._buildActionsDrawer();
        }));
    }

    _toggleActionsDrawer(forceState = null) {
        this._actionsOpen = forceState === null ? !this._actionsOpen : forceState;
        if (!this._actionsOpen)
            this._confirmDelete = false;
        this._buildActionsDrawer();
        this._actionsDrawer.visible = this._actionsOpen;
    }

    _handleCardClick() {
        if (this._hideCodes && !this._temporarilyRevealed) {
            this._temporarilyRevealed = true;
            this._renderCodeText();
            if (this._revealTimeoutId)
                GLib.source_remove(this._revealTimeoutId);
            this._revealTimeoutId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 8000, () => {
                this._revealTimeoutId = 0;
                this._temporarilyRevealed = false;
                this._renderCodeText();
                return GLib.SOURCE_REMOVE;
            });
        }

        if (!this._currentCode)
            this.refresh(Date.now(), true);

        this._options.onCopy?.(this.account, this._currentCode);
        this.showCopiedFeedback();
    }

    showCopiedFeedback() {
        this._copiedBadge.visible = true;
        this._cardButton.add_style_class_name('gauth-just-copied');
        if (this._copiedTimeoutId)
            GLib.source_remove(this._copiedTimeoutId);
        this._copiedTimeoutId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1400, () => {
            this._copiedTimeoutId = 0;
            this._copiedBadge.visible = false;
            this._cardButton.remove_style_class_name('gauth-just-copied');
            return GLib.SOURCE_REMOVE;
        });
    }

    setHideCodes(hidden) {
        this._hideCodes = Boolean(hidden);
        if (!this._hideCodes)
            this._temporarilyRevealed = false;
        this._renderCodeText();
    }

    _renderCodeText() {
        if (this._hideCodes && !this._temporarilyRevealed) {
            const dots = this.account.digits === 8 ? '•••• ••••' : '••• •••';
            this._codeLabel.text = dots;
            this._codeLabel.add_style_class_name('gauth-code-masked');
        } else {
            this._codeLabel.text = formatCode(this._currentCode);
            this._codeLabel.remove_style_class_name('gauth-code-masked');
        }
    }

    refresh(nowMs = Date.now(), force = false) {
        if (this.account.type === 'totp') {
            const timing = getTotpTiming(this.account.period ?? 30, nowMs);
            const expiring = timing.remainingSec <= 5;

            if (force || timing.counter !== this._lastCounter) {
                this._lastCounter = timing.counter;
                try {
                    this._currentCode = generateAccountCode(this.account, nowMs);
                } catch {
                    this._currentCode = '000000';
                }
                this._renderCodeText();
            }

            if (expiring)
                this._codeLabel.add_style_class_name('gauth-code-expiring');
            else
                this._codeLabel.remove_style_class_name('gauth-code-expiring');

            this._pieTimer?.update(timing.fractionRemaining, expiring);
        } else if (force || !this._currentCode) {
            try {
                this._currentCode = generateAccountCode(this.account, nowMs);
            } catch {
                this._currentCode = '000000';
            }
            this._renderCodeText();
        }
    }

    vfunc_destroy() {
        if (this._copiedTimeoutId) {
            GLib.source_remove(this._copiedTimeoutId);
            this._copiedTimeoutId = 0;
        }
        if (this._revealTimeoutId) {
            GLib.source_remove(this._revealTimeoutId);
            this._revealTimeoutId = 0;
        }
        super.vfunc_destroy();
    }
});

import QtQuick
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.plasma.components as PlasmaComponents3

import "otp.js" as Otp

Rectangle {
    id: rowRoot

    required property var accountData
    property real nowMs: Date.now()
    property bool hideCodes: false
    property bool showIssuerIcons: true
    property bool canMoveUp: true
    property bool canMoveDown: true

    signal copyRequested(var account, string code)
    signal hotpRefreshRequested(var account)
    signal showQrRequested(var account)
    signal editRequested(var account)
    signal moveRequested(var account, int delta)
    signal deleteRequested(var account)

    property bool actionsOpen: false
    property bool confirmDelete: false
    property bool justCopied: false
    property bool tempRevealed: false

    readonly property var timing: accountData.type === "totp"
        ? Otp.getTotpTiming(accountData.period || 30, nowMs)
        : ({ remainingSec: 30, fractionRemaining: 1.0 })
    readonly property bool expiring: accountData.type === "totp" && timing.remainingSec <= 5
    readonly property string rawCode: {
        try {
            return Otp.generateAccountCode(accountData, nowMs);
        } catch (e) {
            return "000000";
        }
    }
    readonly property string displayCode: (hideCodes && !tempRevealed)
        ? ((accountData.digits === 8) ? "•••• ••••" : "••• •••")
        : Otp.formatCode(rawCode)

    function escapeHtml(s) {
        return String(s || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    }

    function avatarColor(text) {
        var palette = ["#3daee9", "#da4453", "#f67400", "#27ae60", "#9b59b6", "#1abc9c", "#fdbc4b", "#e91e63"];
        var hash = 0;
        var s = String(text || "A");
        for (var i = 0; i < s.length; i++) hash = ((hash << 5) - hash) + s.charCodeAt(i);
        return palette[Math.abs(hash) % palette.length];
    }

    implicitHeight: contentCol.implicitHeight + Kirigami.Units.smallSpacing * 2
    color: justCopied
        ? Qt.rgba(Kirigami.Theme.positiveTextColor.r, Kirigami.Theme.positiveTextColor.g, Kirigami.Theme.positiveTextColor.b, 0.16)
        : (cardHover.hovered
            ? Qt.rgba(Kirigami.Theme.highlightColor.r, Kirigami.Theme.highlightColor.g, Kirigami.Theme.highlightColor.b, 0.12)
            : "transparent")
    radius: Kirigami.Units.smallSpacing * 1.5

    Behavior on color {
        ColorAnimation { duration: Kirigami.Units.shortDuration }
    }

    Timer {
        id: copiedTimer
        interval: 1400
        onTriggered: rowRoot.justCopied = false
    }

    Timer {
        id: revealTimer
        interval: 8000
        onTriggered: rowRoot.tempRevealed = false
    }

    ColumnLayout {
        id: contentCol
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: Kirigami.Units.smallSpacing * 1.5
        spacing: Kirigami.Units.smallSpacing

        RowLayout {
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing * 1.5

            // Clickable card area
            Item {
                Layout.fillWidth: true
                implicitHeight: cardCol.implicitHeight

                HoverHandler { id: cardHover }

                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: {
                        if (rowRoot.hideCodes && !rowRoot.tempRevealed) {
                            rowRoot.tempRevealed = true;
                            revealTimer.restart();
                        }
                        rowRoot.justCopied = true;
                        copiedTimer.restart();
                        rowRoot.copyRequested(rowRoot.accountData, rowRoot.rawCode);
                    }
                }

                ColumnLayout {
                    id: cardCol
                    anchors.left: parent.left
                    anchors.right: parent.right
                    spacing: 3

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Kirigami.Units.smallSpacing * 1.5

                        Rectangle {
                            visible: rowRoot.showIssuerIcons
                            width: 22
                            height: 22
                            radius: 11
                            color: rowRoot.avatarColor(rowRoot.accountData.issuer || rowRoot.accountData.name)

                            Text {
                                anchors.centerIn: parent
                                text: (rowRoot.accountData.issuer || rowRoot.accountData.name || "?").trim().charAt(0).toUpperCase()
                                color: "#ffffff"
                                font.pixelSize: 11
                                font.bold: true
                            }
                        }

                        PlasmaComponents3.Label {
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                            text: {
                                var iss = rowRoot.escapeHtml(rowRoot.accountData.issuer || "");
                                var nm = rowRoot.escapeHtml(rowRoot.accountData.name || "");
                                if (iss && nm) return "<b>" + iss + "</b> <span style='opacity:0.65'>(" + nm + ")</span>";
                                return "<b>" + (iss || nm) + "</b>";
                            }
                            textFormat: Text.StyledText
                            font.pixelSize: Math.round(Kirigami.Theme.defaultFont.pixelSize * 1.0)
                        }

                        Rectangle {
                            visible: rowRoot.justCopied
                            color: Qt.rgba(Kirigami.Theme.positiveTextColor.r, Kirigami.Theme.positiveTextColor.g, Kirigami.Theme.positiveTextColor.b, 0.20)
                            radius: 9
                            implicitWidth: copiedLbl.implicitWidth + 12
                            implicitHeight: 18

                            Text {
                                id: copiedLbl
                                anchors.centerIn: parent
                                text: i18n("Copied")
                                color: Kirigami.Theme.positiveTextColor
                                font.pixelSize: 10
                                font.bold: true
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Kirigami.Units.smallSpacing * 2

                        Text {
                            Layout.fillWidth: true
                            text: rowRoot.displayCode
                            color: (rowRoot.hideCodes && !rowRoot.tempRevealed)
                                ? Kirigami.Theme.disabledTextColor
                                : (rowRoot.expiring ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.highlightColor)
                            font.pixelSize: 26
                            font.weight: Font.Medium
                            font.letterSpacing: 1.5
                            font.family: Kirigami.Theme.fixedWidthFont.family
                        }

                        PieTimer {
                            visible: rowRoot.accountData.type === "totp"
                            fraction: rowRoot.timing.fractionRemaining
                            expiring: rowRoot.expiring
                        }

                        Rectangle {
                            visible: rowRoot.accountData.type === "hotp"
                            color: "transparent"
                            border.color: Kirigami.Theme.disabledTextColor
                            border.width: 1
                            radius: 4
                            opacity: 0.7
                            implicitWidth: hotpLbl.implicitWidth + 8
                            implicitHeight: 18

                            Text {
                                id: hotpLbl
                                anchors.centerIn: parent
                                text: "HOTP"
                                color: Kirigami.Theme.disabledTextColor
                                font.pixelSize: 10
                                font.bold: true
                            }
                        }
                    }
                }
            }

            // Right side controls (⋮ menu + optional HOTP refresh)
            ColumnLayout {
                Layout.alignment: Qt.AlignVCenter
                spacing: 2

                PlasmaComponents3.ToolButton {
                    icon.name: "overflow-menu"
                    implicitWidth: 28
                    implicitHeight: 28
                    PlasmaComponents3.ToolTip.text: i18n("Account options")
                    PlasmaComponents3.ToolTip.visible: hovered
                    onClicked: {
                        rowRoot.actionsOpen = !rowRoot.actionsOpen;
                        if (!rowRoot.actionsOpen) rowRoot.confirmDelete = false;
                    }
                }

                PlasmaComponents3.ToolButton {
                    visible: rowRoot.accountData.type === "hotp"
                    icon.name: "view-refresh"
                    implicitWidth: 28
                    implicitHeight: 28
                    PlasmaComponents3.ToolTip.text: i18n("Generate next HOTP code")
                    PlasmaComponents3.ToolTip.visible: hovered
                    onClicked: rowRoot.hotpRefreshRequested(rowRoot.accountData)
                }
            }
        }

        // Expandable inline actions drawer
        RowLayout {
            visible: rowRoot.actionsOpen && !rowRoot.confirmDelete
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing

            PlasmaComponents3.Button {
                text: i18n("QR")
                icon.name: "view-barcode-qr"
                onClicked: {
                    rowRoot.actionsOpen = false;
                    rowRoot.showQrRequested(rowRoot.accountData);
                }
            }

            PlasmaComponents3.Button {
                text: i18n("Edit")
                icon.name: "document-edit"
                onClicked: {
                    rowRoot.actionsOpen = false;
                    rowRoot.editRequested(rowRoot.accountData);
                }
            }

            PlasmaComponents3.ToolButton {
                icon.name: "go-up"
                enabled: rowRoot.canMoveUp
                PlasmaComponents3.ToolTip.text: i18n("Move up")
                PlasmaComponents3.ToolTip.visible: hovered
                onClicked: rowRoot.moveRequested(rowRoot.accountData, -1)
            }

            PlasmaComponents3.ToolButton {
                icon.name: "go-down"
                enabled: rowRoot.canMoveDown
                PlasmaComponents3.ToolTip.text: i18n("Move down")
                PlasmaComponents3.ToolTip.visible: hovered
                onClicked: rowRoot.moveRequested(rowRoot.accountData, 1)
            }

            Item { Layout.fillWidth: true }

            PlasmaComponents3.ToolButton {
                icon.name: "edit-delete"
                PlasmaComponents3.ToolTip.text: i18n("Delete account")
                PlasmaComponents3.ToolTip.visible: hovered
                onClicked: rowRoot.confirmDelete = true
            }
        }

        // Inline 2-step delete confirmation
        RowLayout {
            visible: rowRoot.actionsOpen && rowRoot.confirmDelete
            Layout.fillWidth: true
            spacing: Kirigami.Units.smallSpacing * 1.5

            PlasmaComponents3.Label {
                Layout.fillWidth: true
                text: i18n("Delete this account?")
                color: Kirigami.Theme.negativeTextColor
                font.bold: true
            }

            PlasmaComponents3.Button {
                text: i18n("Cancel")
                onClicked: rowRoot.confirmDelete = false
            }

            PlasmaComponents3.Button {
                text: i18n("Delete")
                icon.name: "edit-delete"
                onClicked: {
                    rowRoot.actionsOpen = false;
                    rowRoot.confirmDelete = false;
                    rowRoot.deleteRequested(rowRoot.accountData);
                }
            }
        }

        // Native theme-adaptive Breeze separator
        Kirigami.Separator {
            Layout.fillWidth: true
            Layout.topMargin: 2
            opacity: 0.55
        }
    }
}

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
        var palette = ["#4285f4", "#ea4335", "#fbbc04", "#34a853", "#a142f4", "#24c1e0", "#fa7b17", "#f538a0"];
        var hash = 0;
        var s = String(text || "A");
        for (var i = 0; i < s.length; i++) hash = ((hash << 5) - hash) + s.charCodeAt(i);
        return palette[Math.abs(hash) % palette.length];
    }

    implicitHeight: contentCol.implicitHeight + 10
    color: justCopied
        ? Qt.rgba(0.506, 0.788, 0.584, 0.16)
        : (cardHover.hovered ? Qt.rgba(1, 1, 1, 0.06) : "transparent")
    radius: 10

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
        anchors.margins: 6
        spacing: 4

        RowLayout {
            Layout.fillWidth: true
            spacing: 6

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
                        spacing: 7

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
                            font.pixelSize: 13
                        }

                        Rectangle {
                            visible: rowRoot.justCopied
                            color: Qt.rgba(0.506, 0.788, 0.584, 0.22)
                            radius: 9
                            implicitWidth: copiedLbl.implicitWidth + 12
                            implicitHeight: 18

                            Text {
                                id: copiedLbl
                                anchors.centerIn: parent
                                text: i18n("Copied")
                                color: "#81c995"
                                font.pixelSize: 10
                                font.bold: true
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        Text {
                            Layout.fillWidth: true
                            text: rowRoot.displayCode
                            color: (rowRoot.hideCodes && !rowRoot.tempRevealed)
                                ? Kirigami.Theme.disabledTextColor
                                : (rowRoot.expiring ? "#f28b82" : "#8ab4f8")
                            font.pixelSize: 26
                            font.weight: Font.Medium
                            font.letterSpacing: 1.5
                            font.family: "monospace"
                        }

                        PieTimer {
                            visible: rowRoot.accountData.type === "totp"
                            fraction: rowRoot.timing.fractionRemaining
                            expiring: rowRoot.expiring
                        }

                        Rectangle {
                            visible: rowRoot.accountData.type === "hotp"
                            color: "transparent"
                            border.color: Qt.rgba(1, 1, 1, 0.2)
                            border.width: 1
                            radius: 4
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
                    implicitWidth: 26
                    implicitHeight: 26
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
                    implicitWidth: 26
                    implicitHeight: 26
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
            spacing: 4

            PlasmaComponents3.Button {
                text: i18n("QR")
                icon.name: "view-barcode-qr"
                flat: false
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
            spacing: 6

            PlasmaComponents3.Label {
                Layout.fillWidth: true
                text: i18n("Delete this account?")
                color: "#f28b82"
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

        // Subtle row divider
        Rectangle {
            Layout.fillWidth: true
            Layout.topMargin: 2
            height: 1
            color: Qt.rgba(1, 1, 1, 0.07)
        }
    }
}

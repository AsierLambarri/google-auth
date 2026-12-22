import QtQuick
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.plasma.components as PlasmaComponents3

import "otp.js" as Otp

Rectangle {
    id: rowRoot

    property var accountData: ({})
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

    readonly property string accIssuer: (accountData && accountData.issuer) ? String(accountData.issuer) : ""
    readonly property string accName: (accountData && accountData.name) ? String(accountData.name) : ""
    readonly property string accType: (accountData && accountData.type) ? String(accountData.type) : "totp"
    readonly property int accDigits: (accountData && accountData.digits === 8) ? 8 : 6
    readonly property int accPeriod: (accountData && accountData.period > 0) ? accountData.period : 30

    readonly property var timing: accType === "totp"
        ? Otp.getTotpTiming(accPeriod, nowMs)
        : ({ remainingSec: 30, fractionRemaining: 1.0 })
    readonly property bool expiring: accType === "totp" && timing.remainingSec <= 5
    readonly property string rawCode: {
        if (!accountData || !accountData.secret) return "000000";
        try {
            return Otp.generateAccountCode(accountData, nowMs);
        } catch (e) {
            return "000000";
        }
    }
    readonly property string displayCode: (hideCodes && !tempRevealed)
        ? ((accDigits === 8) ? "•••• ••••" : "••• •••")
        : Otp.formatCode(rawCode)

    function avatarColor(text) {
        var palette = ["#3daee9", "#da4453", "#f67400", "#27ae60", "#9b59b6", "#1abc9c", "#fdbc4b", "#e91e63"];
        var hash = 0;
        var s = String(text || "A");
        for (var i = 0; i < s.length; i++) hash = ((hash << 5) - hash) + s.charCodeAt(i);
        return palette[Math.abs(hash) % palette.length];
    }

    implicitHeight: contentCol.implicitHeight + Kirigami.Units.smallSpacing * 3
    height: implicitHeight
    clip: true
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
                Layout.preferredHeight: cardCol.implicitHeight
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
                    anchors.top: parent.top
                    spacing: Kirigami.Units.smallSpacing

                    // Account header line: Avatar + Issuer + (Account) + Copied badge
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Kirigami.Units.smallSpacing * 1.5

                        Rectangle {
                            visible: rowRoot.showIssuerIcons
                            Layout.preferredWidth: 22
                            Layout.preferredHeight: 22
                            Layout.minimumWidth: 22
                            Layout.maximumWidth: 22
                            Layout.alignment: Qt.AlignVCenter
                            radius: 11
                            color: rowRoot.avatarColor(rowRoot.accIssuer || rowRoot.accName)

                            PlasmaComponents3.Label {
                                anchors.centerIn: parent
                                text: (rowRoot.accIssuer || rowRoot.accName || "?").trim().charAt(0).toUpperCase()
                                textFormat: Text.PlainText
                                color: "#ffffff"
                                font.pointSize: Math.max(8, Math.round(Kirigami.Theme.smallFont.pointSize))
                                font.bold: true
                            }
                        }

                        PlasmaComponents3.Label {
                            visible: rowRoot.accIssuer !== ""
                            text: rowRoot.accIssuer
                            textFormat: Text.PlainText
                            font.weight: Font.DemiBold
                            elide: Text.ElideRight
                            Layout.fillWidth: rowRoot.accName === ""
                            Layout.maximumWidth: rowRoot.accName !== "" ? Math.max(80, cardCol.width * 0.52) : cardCol.width
                            Layout.alignment: Qt.AlignVCenter
                        }

                        PlasmaComponents3.Label {
                            visible: rowRoot.accName !== ""
                            text: rowRoot.accIssuer !== "" ? "(" + rowRoot.accName + ")" : rowRoot.accName
                            textFormat: Text.PlainText
                            font.weight: rowRoot.accIssuer === "" ? Font.DemiBold : Font.Normal
                            opacity: rowRoot.accIssuer !== "" ? 0.68 : 1.0
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                            Layout.alignment: Qt.AlignVCenter
                        }

                        Rectangle {
                            visible: rowRoot.justCopied
                            Layout.preferredWidth: copiedLbl.implicitWidth + 12
                            Layout.preferredHeight: 18
                            Layout.alignment: Qt.AlignVCenter
                            color: Qt.rgba(Kirigami.Theme.positiveTextColor.r, Kirigami.Theme.positiveTextColor.g, Kirigami.Theme.positiveTextColor.b, 0.20)
                            radius: 9

                            PlasmaComponents3.Label {
                                id: copiedLbl
                                anchors.centerIn: parent
                                text: i18n("Copied")
                                textFormat: Text.PlainText
                                color: Kirigami.Theme.positiveTextColor
                                font.pointSize: Math.max(7, Math.round(Kirigami.Theme.smallFont.pointSize * 0.9))
                                font.bold: true
                            }
                        }
                    }

                    // Code + PieTimer / HOTP tag line
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Kirigami.Units.smallSpacing * 2

                        PlasmaComponents3.Label {
                            Layout.fillWidth: true
                            Layout.alignment: Qt.AlignVCenter
                            text: rowRoot.displayCode
                            textFormat: Text.PlainText
                            color: (rowRoot.hideCodes && !rowRoot.tempRevealed)
                                ? Kirigami.Theme.disabledTextColor
                                : (rowRoot.expiring ? Kirigami.Theme.negativeTextColor : Kirigami.Theme.highlightColor)
                            font.pointSize: Math.max(16, Math.round((Kirigami.Theme.defaultFont.pointSize > 0 ? Kirigami.Theme.defaultFont.pointSize : 10) * 1.85))
                            font.weight: Font.DemiBold
                            font.letterSpacing: 1.2
                            font.family: Kirigami.Theme.fixedWidthFont.family
                            elide: Text.ElideRight
                        }

                        PieTimer {
                            visible: rowRoot.accType === "totp"
                            Layout.preferredWidth: 24
                            Layout.preferredHeight: 24
                            Layout.minimumWidth: 24
                            Layout.minimumHeight: 24
                            Layout.alignment: Qt.AlignVCenter
                            fraction: rowRoot.timing.fractionRemaining
                            expiring: rowRoot.expiring
                        }

                        Rectangle {
                            visible: rowRoot.accType === "hotp"
                            Layout.preferredWidth: hotpLbl.implicitWidth + 10
                            Layout.preferredHeight: 18
                            Layout.alignment: Qt.AlignVCenter
                            color: "transparent"
                            border.color: Kirigami.Theme.disabledTextColor
                            border.width: 1
                            radius: 4
                            opacity: 0.75

                            PlasmaComponents3.Label {
                                id: hotpLbl
                                anchors.centerIn: parent
                                text: "HOTP"
                                textFormat: Text.PlainText
                                color: Kirigami.Theme.disabledTextColor
                                font.pointSize: Math.max(7, Math.round(Kirigami.Theme.smallFont.pointSize * 0.9))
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
                    Layout.preferredWidth: 28
                    Layout.preferredHeight: 28
                    PlasmaComponents3.ToolTip.text: i18n("Account options")
                    PlasmaComponents3.ToolTip.visible: hovered
                    onClicked: {
                        rowRoot.actionsOpen = !rowRoot.actionsOpen;
                        if (!rowRoot.actionsOpen) rowRoot.confirmDelete = false;
                    }
                }

                PlasmaComponents3.ToolButton {
                    visible: rowRoot.accType === "hotp"
                    icon.name: "view-refresh"
                    Layout.preferredWidth: 28
                    Layout.preferredHeight: 28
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
                textFormat: Text.PlainText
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

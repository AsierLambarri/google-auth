import QtQuick
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.plasma.plasmoid
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.components as PlasmaComponents3
import org.kde.plasma.plasma5support as Plasma5Support

PlasmoidItem {
    id: root

    property var accounts: []
    property string lastRevision: ""
    property string loadError: ""
    property string activePanel: "list" // "list" | "drawer" | "add"
    property string searchQuery: ""
    property string toastMessage: ""
    property real nowMs: Date.now()

    readonly property string binDir: "$HOME/.local/share/google-authenticator-kde/bin"
    readonly property string cliBin: binDir + "/gauth-cli"
    readonly property string helperBin: binDir + "/gauth-helper"

    readonly property var filteredAccounts: {
        var q = searchQuery.trim().toLowerCase();
        if (!q) return accounts;
        var out = [];
        for (var i = 0; i < accounts.length; i++) {
            var a = accounts[i];
            if ((a.issuer || "").toLowerCase().indexOf(q) !== -1 ||
                (a.name || "").toLowerCase().indexOf(q) !== -1) {
                out.push(a);
            }
        }
        return out;
    }

    switchWidth: Kirigami.Units.gridUnit * 16
    switchHeight: Kirigami.Units.gridUnit * 20

    toolTipMainText: i18n("Google Authenticator")
    toolTipSubText: accounts.length === 1
        ? i18n("1 account")
        : i18n("%1 accounts", accounts.length)

    // Hidden native Qt6 clipboard helper (works on Wayland & X11 inside plasmashell)
    TextEdit {
        id: clipboardHelper
        visible: false
    }

    function copyToClipboard(text) {
        clipboardHelper.text = text;
        clipboardHelper.selectAll();
        clipboardHelper.copy();
    }

    function showToast(msg) {
        toastMessage = msg;
        toastTimer.restart();
    }

    function isSafeId(val) {
        return /^[a-zA-Z0-9_-]+$/.test(String(val || ""));
    }

    function runCli(subcmd) {
        var cmd = cliBin + " " + subcmd;
        cliRunner.disconnectSource(cmd);
        cliRunner.connectSource(cmd);
    }

    function reloadAccounts() {
        runCli("load");
    }

    function launchHelper(mode, accountId) {
        root.expanded = false;
        var safeMode = /^[a-z]+$/.test(mode) ? mode : "webcam";
        var extra = (accountId && isSafeId(accountId)) ? (" --id " + accountId) : "";
        var cmd = "nohup " + helperBin + " --mode " + safeMode + extra + " >/dev/null 2>&1 &";
        helperLauncher.disconnectSource(cmd);
        helperLauncher.connectSource(cmd);
    }

    Plasma5Support.DataSource {
        id: cliRunner
        engine: "executable"
        connectedSources: []

        onNewData: function(sourceName, data) {
            disconnectSource(sourceName);
            var stdout = (data["stdout"] || "").trim();
            var stderr = (data["stderr"] || "").trim();
            if (!stdout) {
                if (sourceName.indexOf(" load") !== -1) {
                    root.loadError = stderr || i18n("Could not run gauth-cli. Re-run kde/install.sh.");
                }
                return;
            }
            try {
                var parsed = JSON.parse(stdout);
                if (!parsed.ok) {
                    if (sourceName.indexOf(" load") !== -1) {
                        root.loadError = parsed.error || i18n("Could not access KWallet / Secret Service.");
                    } else {
                        root.showToast(parsed.error || i18n("Operation failed"));
                    }
                    return;
                }
                if (sourceName.indexOf(" revision") !== -1) {
                    if (parsed.revision && parsed.revision !== root.lastRevision) {
                        root.lastRevision = parsed.revision;
                        root.reloadAccounts();
                    }
                    return;
                }
                root.loadError = "";
                root.accounts = parsed.accounts || [];
                root.lastRevision = parsed.revision || root.lastRevision;
                root.nowMs = Date.now();
            } catch (e) {
                root.loadError = i18n("Invalid response from Secret Service helper.");
            }
        }
    }

    Plasma5Support.DataSource {
        id: helperLauncher
        engine: "executable"
        connectedSources: []
        onNewData: function(sourceName) {
            disconnectSource(sourceName);
        }
    }

    // Zero-idle-CPU live pie timer (ONLY runs when popup is expanded and accounts exist)
    Timer {
        id: tickTimer
        interval: 150
        repeat: true
        running: root.expanded && root.accounts.length > 0
        onTriggered: root.nowMs = Date.now()
    }

    // Gentle revision poll ONLY while popup is expanded
    Timer {
        id: syncPollTimer
        interval: 2000
        repeat: true
        running: root.expanded
        onTriggered: root.runCli("revision")
    }

    Timer {
        id: toastTimer
        interval: 2200
        onTriggered: root.toastMessage = ""
    }

    onExpandedChanged: {
        if (expanded) {
            activePanel = "list";
            nowMs = Date.now();
            reloadAccounts();
        } else {
            searchQuery = "";
        }
    }

    Component.onCompleted: {
        reloadAccounts();
    }

    compactRepresentation: MouseArea {
        id: compactRoot
        hoverEnabled: true
        acceptedButtons: Qt.LeftButton
        onClicked: root.expanded = !root.expanded

        Kirigami.Icon {
            anchors.centerIn: parent
            width: Math.min(parent.width, parent.height, Kirigami.Units.iconSizes.medium)
            height: width
            source: Qt.resolvedUrl("../images/gauth-symbolic.svg")
            isMask: true
            color: Kirigami.Theme.textColor
        }
    }

    fullRepresentation: Item {
        Layout.preferredWidth: 364
        Layout.preferredHeight: 520
        Layout.minimumWidth: 320
        Layout.minimumHeight: 380

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 8
            spacing: 6

            // Header bar (matching Google Authenticator mobile & GNOME extension)
            RowLayout {
                Layout.fillWidth: true
                spacing: 4

                PlasmaComponents3.ToolButton {
                    icon.name: "application-menu"
                    checked: root.activePanel === "drawer"
                    PlasmaComponents3.ToolTip.text: i18n("Transfer & Manage")
                    PlasmaComponents3.ToolTip.visible: hovered
                    onClicked: root.activePanel = (root.activePanel === "drawer" ? "list" : "drawer")
                }

                Item { Layout.fillWidth: true }

                Image {
                    source: Qt.resolvedUrl("../images/gauth-color.svg")
                    sourceSize.width: 20
                    sourceSize.height: 20
                    width: 20
                    height: 20
                }

                PlasmaComponents3.Label {
                    text: i18n("Authenticator")
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                }

                Item { Layout.fillWidth: true }

                PlasmaComponents3.ToolButton {
                    icon.name: Plasmoid.configuration.hideCodes ? "password-show-off" : "password-show-on"
                    PlasmaComponents3.ToolTip.text: Plasmoid.configuration.hideCodes
                        ? i18n("Show codes")
                        : i18n("Hide codes (privacy mode)")
                    PlasmaComponents3.ToolTip.visible: hovered
                    onClicked: Plasmoid.configuration.hideCodes = !Plasmoid.configuration.hideCodes
                }

                PlasmaComponents3.ToolButton {
                    icon.name: "list-add"
                    checked: root.activePanel === "add"
                    PlasmaComponents3.ToolTip.text: i18n("Add account")
                    PlasmaComponents3.ToolTip.visible: hovered
                    onClicked: root.activePanel = (root.activePanel === "add" ? "list" : "add")
                }
            }

            Rectangle {
                Layout.fillWidth: true
                height: 1
                color: Qt.rgba(1, 1, 1, 0.08)
            }

            // Navigation Drawer (Transfer & Manage)
            ColumnLayout {
                visible: root.activePanel === "drawer"
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 6

                PlasmaComponents3.Label {
                    text: i18n("TRANSFER & MANAGE")
                    font.pixelSize: 11
                    font.bold: true
                    opacity: 0.65
                }

                Repeater {
                    model: [
                        { icon: "camera-photo", title: i18n("Import from phone (Transfer QR)"), sub: i18n("Scan Google Authenticator export QR with webcam"), mode: "webcam" },
                        { icon: "view-barcode-qr", title: i18n("Export accounts to phone"), sub: i18n("Show Transfer QR codes for Google Authenticator"), mode: "export" },
                        { icon: "spectacle", title: i18n("Scan QR from screen"), sub: i18n("Capture a QR code anywhere on your desktop"), mode: "screen" },
                        { icon: "image-x-generic", title: i18n("Import QR from image file"), sub: i18n("Open a screenshot or photo of a QR code"), mode: "image" },
                        { icon: "document-edit", title: i18n("Manage & reorder accounts"), sub: i18n("Edit labels, reorder, or inspect accounts"), mode: "manage" }
                    ]

                    PlasmaComponents3.ItemDelegate {
                        Layout.fillWidth: true
                        icon.name: modelData.icon
                        text: modelData.title
                        onClicked: {
                            root.activePanel = "list";
                            root.launchHelper(modelData.mode, "");
                        }
                    }
                }

                PlasmaComponents3.ItemDelegate {
                    Layout.fillWidth: true
                    icon.name: "configure"
                    text: i18n("Widget settings")
                    onClicked: {
                        root.activePanel = "list";
                        var act = Plasmoid.internalAction("configure");
                        if (act) act.trigger();
                    }
                }

                Item { Layout.fillHeight: true }
            }

            // Quick Add Panel (+)
            ColumnLayout {
                visible: root.activePanel === "add"
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 6

                PlasmaComponents3.Label {
                    text: i18n("ADD ACCOUNT")
                    font.pixelSize: 11
                    font.bold: true
                    opacity: 0.65
                }

                Repeater {
                    model: [
                        { icon: "camera-photo", title: i18n("Scan a QR code (Webcam)"), mode: "webcam" },
                        { icon: "spectacle", title: i18n("Scan QR from screen"), mode: "screen" },
                        { icon: "image-x-generic", title: i18n("Import QR from image"), mode: "image" },
                        { icon: "dialog-password", title: i18n("Enter a setup key"), mode: "manual" }
                    ]

                    PlasmaComponents3.ItemDelegate {
                        Layout.fillWidth: true
                        icon.name: modelData.icon
                        text: modelData.title
                        onClicked: {
                            root.activePanel = "list";
                            root.launchHelper(modelData.mode, "");
                        }
                    }
                }

                Item { Layout.fillHeight: true }
            }

            // Main Account List View
            ColumnLayout {
                visible: root.activePanel === "list"
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 6

                // Search bar (native Plasma 6 Kirigami.SearchField)
                Kirigami.SearchField {
                    id: searchField
                    visible: root.accounts.length > 0
                    Layout.fillWidth: true
                    placeholderText: i18n("Search accounts…")
                    text: root.searchQuery
                    onTextChanged: root.searchQuery = text
                }

                // Error state
                ColumnLayout {
                    visible: root.loadError !== ""
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: 10

                    Item { Layout.fillHeight: true }
                    PlasmaComponents3.Label {
                        Layout.alignment: Qt.AlignHCenter
                        text: i18n("Could not read KWallet / Secret Service")
                        font.bold: true
                    }
                    PlasmaComponents3.Label {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        opacity: 0.72
                        text: root.loadError
                    }
                    PlasmaComponents3.Button {
                        Layout.alignment: Qt.AlignHCenter
                        text: i18n("Retry")
                        icon.name: "view-refresh"
                        onClicked: root.reloadAccounts()
                    }
                    Item { Layout.fillHeight: true }
                }

                // Empty state
                ColumnLayout {
                    visible: root.loadError === "" && root.accounts.length === 0
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    spacing: 10

                    Item { Layout.fillHeight: true }
                    Image {
                        Layout.alignment: Qt.AlignHCenter
                        source: Qt.resolvedUrl("../images/gauth-color.svg")
                        sourceSize.width: 46
                        sourceSize.height: 46
                        width: 46
                        height: 46
                    }
                    PlasmaComponents3.Label {
                        Layout.alignment: Qt.AlignHCenter
                        text: i18n("Link Google Authenticator")
                        font.pixelSize: 15
                        font.bold: true
                    }
                    PlasmaComponents3.Label {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        opacity: 0.72
                        font.pixelSize: 12
                        text: i18n("On your phone, open Google Authenticator → Menu → Transfer accounts → Export accounts, then scan the QR code here.")
                    }
                    PlasmaComponents3.Button {
                        Layout.fillWidth: true
                        text: i18n("Import from Phone (Webcam QR)")
                        icon.name: "camera-photo"
                        highlighted: true
                        onClicked: root.launchHelper("webcam", "")
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        PlasmaComponents3.Button {
                            Layout.fillWidth: true
                            text: i18n("Scan Screen")
                            onClicked: root.launchHelper("screen", "")
                        }
                        PlasmaComponents3.Button {
                            Layout.fillWidth: true
                            text: i18n("Setup Key")
                            onClicked: root.launchHelper("manual", "")
                        }
                    }
                    Item { Layout.fillHeight: true }
                }

                // Scrollable account cards
                PlasmaComponents3.ScrollView {
                    visible: root.loadError === "" && root.accounts.length > 0
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true

                    ListView {
                        id: accountListView
                        model: root.filteredAccounts
                        spacing: 2
                        clip: true

                        delegate: AccountRow {
                            width: accountListView.width
                            accountData: modelData
                            nowMs: root.nowMs
                            hideCodes: Plasmoid.configuration.hideCodes
                            showIssuerIcons: Plasmoid.configuration.showIssuerIcons
                            canMoveUp: root.searchQuery === "" && index > 0
                            canMoveDown: root.searchQuery === "" && index < root.accounts.length - 1

                            onCopyRequested: function(account, code) {
                                root.copyToClipboard(code);
                                if (Plasmoid.configuration.showCopyToast) {
                                    root.showToast(i18n("Copied code for %1", account.issuer || account.name));
                                }
                                if (Plasmoid.configuration.closeOnCopy) {
                                    root.expanded = false;
                                }
                            }
                            onHotpRefreshRequested: function(account) {
                                if (root.isSafeId(account.id)) {
                                    root.runCli("increment-hotp " + account.id);
                                    root.showToast(i18n("Generated next code for %1", account.issuer || account.name));
                                }
                            }
                            onShowQrRequested: function(account) {
                                root.launchHelper("export", account.id);
                            }
                            onEditRequested: function(account) {
                                root.launchHelper("edit", account.id);
                            }
                            onMoveRequested: function(account, delta) {
                                if (root.isSafeId(account.id)) {
                                    root.runCli("move " + account.id + " " + (delta < 0 ? "-1" : "1"));
                                }
                            }
                            onDeleteRequested: function(account) {
                                if (root.isSafeId(account.id)) {
                                    root.runCli("delete " + account.id);
                                    root.showToast(i18n("Removed %1", account.issuer || account.name));
                                }
                            }
                        }
                    }
                }
            }

            // Toast snackbar
            Rectangle {
                visible: root.toastMessage !== ""
                Layout.fillWidth: true
                radius: 8
                color: Qt.rgba(0.18, 0.19, 0.21, 0.95)
                border.color: Qt.rgba(0.54, 0.71, 0.97, 0.35)
                border.width: 1
                implicitHeight: toastLbl.implicitHeight + 12

                PlasmaComponents3.Label {
                    id: toastLbl
                    anchors.centerIn: parent
                    text: root.toastMessage
                    font.pixelSize: 12
                }
            }

            // Footer
            Rectangle {
                Layout.fillWidth: true
                height: 1
                color: Qt.rgba(1, 1, 1, 0.08)
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 6

                PlasmaComponents3.Label {
                    Layout.fillWidth: true
                    opacity: 0.68
                    font.pixelSize: 12
                    text: root.accounts.length === 1
                        ? i18n("1 account")
                        : i18n("%1 accounts", root.accounts.length)
                }

                PlasmaComponents3.Button {
                    text: i18n("Transfer QR")
                    icon.name: "view-barcode-qr"
                    onClicked: root.launchHelper("export", "")
                }

                PlasmaComponents3.Button {
                    text: i18n("Scan QR")
                    icon.name: "camera-photo"
                    highlighted: true
                    onClicked: root.launchHelper("webcam", "")
                }
            }
        }
    }
}

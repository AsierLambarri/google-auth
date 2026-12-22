import QtQuick
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.plasma.plasmoid
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.components as PlasmaComponents3
import org.kde.plasma.extras as PlasmaExtras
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

    switchWidth: Kirigami.Units.gridUnit * 14
    switchHeight: Kirigami.Units.gridUnit * 17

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
        if (root.expanded) {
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
        readonly property bool isVertical: Plasmoid.formFactor === PlasmaCore.Types.Vertical
        readonly property int targetIconSize: 19
        readonly property int effectiveIconSize: isVertical
            ? Math.min(targetIconSize, Math.max(12, width - 4))
            : Math.min(targetIconSize, Math.max(12, height - 4))

        Layout.minimumWidth: isVertical ? -1 : (effectiveIconSize + Kirigami.Units.smallSpacing * 3)
        Layout.preferredWidth: isVertical ? -1 : Layout.minimumWidth
        Layout.maximumWidth: isVertical ? -1 : Layout.minimumWidth
        Layout.fillWidth: isVertical

        Layout.minimumHeight: isVertical ? (effectiveIconSize + Kirigami.Units.smallSpacing * 3) : -1
        Layout.preferredHeight: isVertical ? Layout.minimumHeight : -1
        Layout.maximumHeight: isVertical ? Layout.minimumHeight : -1
        Layout.fillHeight: !isVertical

        hoverEnabled: true
        acceptedButtons: Qt.LeftButton
        cursorShape: Qt.PointingHandCursor
        onClicked: root.expanded = !root.expanded

        Rectangle {
            anchors.fill: parent
            anchors.topMargin: compactRoot.isVertical ? 0 : 2
            anchors.bottomMargin: compactRoot.isVertical ? 0 : 2
            anchors.leftMargin: compactRoot.isVertical ? 2 : 0
            anchors.rightMargin: compactRoot.isVertical ? 2 : 0
            radius: Kirigami.Units.cornerRadius
            color: {
                if (root.expanded) {
                    return Qt.alpha(Kirigami.Theme.highlightColor, 0.18);
                }
                if (compactRoot.containsMouse) {
                    return Qt.alpha(Kirigami.Theme.textColor, 0.09);
                }
                return "transparent";
            }
            border.width: root.expanded ? 1 : 0
            border.color: Kirigami.Theme.highlightColor

            Behavior on color {
                ColorAnimation { duration: Kirigami.Units.shortDuration }
            }
        }

        Kirigami.Icon {
            anchors.centerIn: parent
            implicitWidth: compactRoot.effectiveIconSize
            implicitHeight: compactRoot.effectiveIconSize
            width: compactRoot.effectiveIconSize
            height: compactRoot.effectiveIconSize
            source: Qt.resolvedUrl("../images/gauth-symbolic.svg")
            isMask: true
            active: compactRoot.containsMouse
            color: Kirigami.Theme.textColor
        }
    }

    fullRepresentation: PlasmaExtras.Representation {
        Layout.preferredWidth: Kirigami.Units.gridUnit * 17
        Layout.preferredHeight: Math.round(Kirigami.Units.gridUnit * 23.8)
        Layout.minimumWidth: Kirigami.Units.gridUnit * 15
        Layout.minimumHeight: Kirigami.Units.gridUnit * 17
        collapseMarginsHint: true

        // Native Plasma 6 shaded Breeze header bar (matches Networks, Bluetooth, Volume)
        header: PlasmaExtras.PlasmoidHeading {
            contentItem: ColumnLayout {
                spacing: Kirigami.Units.smallSpacing

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Kirigami.Units.smallSpacing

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
                        Layout.preferredWidth: 20
                        Layout.preferredHeight: 20
                        Layout.alignment: Qt.AlignVCenter
                    }

                    Kirigami.Heading {
                        level: 4
                        text: i18n("Authenticator")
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

                // Native Plasma 6 search field tucked cleanly inside the heading bar
                Kirigami.SearchField {
                    id: searchField
                    visible: root.activePanel === "list" && root.accounts.length > 0
                    Layout.fillWidth: true
                    placeholderText: i18n("Search accounts…")
                    text: root.searchQuery
                    onTextChanged: root.searchQuery = text
                }
            }
        }

        // Main content area
        contentItem: ColumnLayout {
            spacing: Kirigami.Units.smallSpacing

            // Native Kirigami inline toast banner
            Kirigami.InlineMessage {
                Layout.fillWidth: true
                Layout.margins: Kirigami.Units.smallSpacing
                type: Kirigami.MessageType.Positive
                visible: root.toastMessage !== ""
                text: root.toastMessage
            }

            // Navigation Drawer (Transfer & Manage)
            PlasmaComponents3.ScrollView {
                visible: root.activePanel === "drawer"
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: availableWidth

                ColumnLayout {
                    width: parent.width
                    spacing: 2

                    PlasmaComponents3.Label {
                        Layout.margins: Kirigami.Units.smallSpacing * 2
                        text: i18n("TRANSFER & MANAGE")
                        font: Kirigami.Theme.smallFont
                        opacity: 0.65
                    }

                    Repeater {
                        model: [
                            { icon: "camera-photo", title: i18n("Import from phone (Transfer QR)"), mode: "webcam" },
                            { icon: "view-barcode-qr", title: i18n("Export accounts to phone"), mode: "export" },
                            { icon: "spectacle", title: i18n("Scan QR from screen"), mode: "screen" },
                            { icon: "image-x-generic", title: i18n("Import QR from image file"), mode: "image" },
                            { icon: "document-edit", title: i18n("Manage & reorder accounts"), mode: "manage" }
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

                    Kirigami.Separator {
                        Layout.fillWidth: true
                        Layout.margins: Kirigami.Units.smallSpacing
                    }

                    PlasmaComponents3.ItemDelegate {
                        Layout.fillWidth: true
                        icon.name: "configure"
                        text: i18n("Configure Authenticator…")
                        onClicked: {
                            root.activePanel = "list";
                            var act = Plasmoid.internalAction("configure");
                            if (act) act.trigger();
                        }
                    }
                }
            }

            // Quick Add Panel (+)
            PlasmaComponents3.ScrollView {
                visible: root.activePanel === "add"
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: availableWidth

                ColumnLayout {
                    width: parent.width
                    spacing: 2

                    PlasmaComponents3.Label {
                        Layout.margins: Kirigami.Units.smallSpacing * 2
                        text: i18n("ADD ACCOUNT")
                        font: Kirigami.Theme.smallFont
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
                }
            }

            // Error state (native PlasmaExtras.PlaceholderMessage)
            Item {
                visible: root.activePanel === "list" && root.loadError !== ""
                Layout.fillWidth: true
                Layout.fillHeight: true

                PlasmaExtras.PlaceholderMessage {
                    anchors.centerIn: parent
                    width: parent.width - (Kirigami.Units.largeSpacing * 4)
                    iconName: "dialog-error"
                    text: i18n("Could not read KWallet / Secret Service")
                    explanation: root.loadError
                    helpfulAction: Kirigami.Action {
                        icon.name: "view-refresh"
                        text: i18n("Retry")
                        onTriggered: root.reloadAccounts()
                    }
                }
            }

            // Empty state (native PlasmaExtras.PlaceholderMessage + quick actions)
            ColumnLayout {
                visible: root.activePanel === "list" && root.loadError === "" && root.accounts.length === 0
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.margins: Kirigami.Units.largeSpacing
                spacing: Kirigami.Units.mediumSpacing

                Item { Layout.fillHeight: true }

                PlasmaExtras.PlaceholderMessage {
                    Layout.fillWidth: true
                    iconName: "security-high"
                    text: i18n("Link Google Authenticator")
                    explanation: i18n("On your phone, open Google Authenticator → Menu → Transfer accounts → Export accounts, then scan the QR code here.")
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
                    spacing: Kirigami.Units.smallSpacing * 2

                    PlasmaComponents3.Button {
                        Layout.fillWidth: true
                        text: i18n("Scan Screen")
                        icon.name: "spectacle"
                        onClicked: root.launchHelper("screen", "")
                    }
                    PlasmaComponents3.Button {
                        Layout.fillWidth: true
                        text: i18n("Setup Key")
                        icon.name: "dialog-password"
                        onClicked: root.launchHelper("manual", "")
                    }
                }

                Item { Layout.fillHeight: true }
            }

            // No search results state
            Item {
                visible: root.activePanel === "list" && root.loadError === "" && root.accounts.length > 0 && root.filteredAccounts.length === 0
                Layout.fillWidth: true
                Layout.fillHeight: true

                PlasmaExtras.PlaceholderMessage {
                    anchors.centerIn: parent
                    width: parent.width - (Kirigami.Units.largeSpacing * 4)
                    iconName: "edit-find"
                    text: i18n("No matching accounts")
                    explanation: i18n("No accounts match \"%1\"", root.searchQuery)
                }
            }

            // Scrollable account cards
            PlasmaComponents3.ScrollView {
                visible: root.activePanel === "list" && root.loadError === "" && root.filteredAccounts.length > 0
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: availableWidth
                clip: true

                ListView {
                    id: accountListView
                    model: root.filteredAccounts
                    leftMargin: Kirigami.Units.smallSpacing
                    rightMargin: Kirigami.Units.smallSpacing
                    topMargin: Kirigami.Units.smallSpacing
                    bottomMargin: Kirigami.Units.smallSpacing
                    spacing: 2
                    clip: true

                    delegate: AccountRow {
                        required property var modelData
                        required property int index
                        width: Math.max(0, accountListView.width - accountListView.leftMargin - accountListView.rightMargin)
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

        // Native Plasma 6 shaded Breeze footer bar
        footer: PlasmaExtras.PlasmoidHeading {
            position: PlasmaExtras.PlasmoidHeading.Footer

            contentItem: RowLayout {
                spacing: Kirigami.Units.smallSpacing

                PlasmaComponents3.Label {
                    Layout.fillWidth: true
                    opacity: 0.72
                    font: Kirigami.Theme.smallFont
                    elide: Text.ElideRight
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

import QtQuick
import QtQuick.Controls as QQC2
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kcmutils as KCM

KCM.SimpleKCM {
    id: configPage

    property alias cfg_hideCodes: hideCodesCheck.checked
    property alias cfg_closeOnCopy: closeOnCopyCheck.checked
    property alias cfg_showIssuerIcons: showIconsCheck.checked
    property alias cfg_showCopyToast: showToastCheck.checked

    Kirigami.FormLayout {
        QQC2.CheckBox {
            id: showIconsCheck
            Kirigami.FormData.label: i18n("Appearance:")
            text: i18n("Show service initial badges")
        }

        QQC2.CheckBox {
            id: hideCodesCheck
            Kirigami.FormData.label: i18n("Privacy:")
            text: i18n("Hide codes as dots until clicked (privacy mode)")
        }

        QQC2.CheckBox {
            id: closeOnCopyCheck
            Kirigami.FormData.label: i18n("Behavior:")
            text: i18n("Close popup automatically after copying a code")
        }

        QQC2.CheckBox {
            id: showToastCheck
            text: i18n("Show copy confirmation banner")
        }

        Kirigami.Separator {
            Kirigami.FormData.isSection: true
            Kirigami.FormData.label: i18n("Placement & Storage")
        }

        QQC2.Label {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            opacity: 0.78
            text: i18n("Tip: You can place Google Authenticator directly on your panel (1-click) or inside the System Tray (Configure System Tray → Entries → Google Authenticator). All secrets are stored encrypted in KWallet / Secret Service.")
        }
    }
}

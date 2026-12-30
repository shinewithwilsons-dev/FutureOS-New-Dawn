// SPDX-FileCopyrightText: © 2026 Toparma Ltd
import QtQuick
import QtQuick.Controls as QQC2
import org.kde.kcmutils as KCM
import org.kde.kirigami as Kirigami

KCM.SimpleKCM {
    property alias cfg_showNames: names.checked
    Kirigami.FormLayout {
        QQC2.CheckBox {
            id: names
            text: i18n("Show the name under each icon")
        }
    }
}

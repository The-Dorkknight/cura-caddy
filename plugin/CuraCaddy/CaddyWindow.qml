// Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
// Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
// Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
import QtQuick 2.15
import QtQuick.Window 2.15
import QtQuick.Controls 2.15

import UM 1.5 as UM
import Cura 1.1 as Cura

Window
{
    id: win
    title: panel.title
    flags: Qt.Dialog | Qt.CustomizeWindowHint | Qt.WindowTitleHint | Qt.WindowSystemMenuHint | Qt.WindowCloseButtonHint
    modality: Qt.NonModal
    width: 350 * screenScaleFactor
    height: 600 * screenScaleFactor
    minimumWidth: 310 * screenScaleFactor
    minimumHeight: 240 * screenScaleFactor
    color: UM.Theme.getColor("main_background")

    readonly property int gap: UM.Theme.getSize("default_margin").width

    onXChanged: settle.restart()
    onYChanged: settle.restart()
    onWidthChanged: settle.restart()
    onHeightChanged: settle.restart()
    onClosing: { keys.forceActiveFocus(); panel.remember(); panel.closed() }
    Timer { id: settle; interval: 400; onTriggered: panel.remember() }

    Item
    {
        id: keys
        anchors.fill: parent
        focus: true
        // the same keys as in Cura's own window
        Keys.onEscapePressed: panel.send("cancel=1")
        Keys.onReturnPressed: panel.send("enter=1")
        Keys.onEnterPressed: panel.send("enter=1")
        Keys.onPressed: (event) => { if (event.modifiers === Qt.NoModifier || event.modifiers === Qt.ShiftModifier) event.accepted = panel.key(event.key) }
        Keys.onTabPressed: (event) => { event.accepted = panel.key(Qt.Key_Tab) }
        Keys.onBacktabPressed: (event) => { event.accepted = panel.key(Qt.Key_Backtab) }

        ScrollView
        {
            id: scroll
            anchors { left: parent.left; right: parent.right; top: parent.top; bottom: foot.top; margins: win.gap; rightMargin: 2 }
            clip: true
            contentWidth: availableWidth
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            ScrollBar.vertical: UM.ScrollBar
            {
                parent: scroll
                anchors { top: parent.top; right: parent.right; bottom: parent.bottom }
            }
            CaddyPanel { panelWidth: Math.floor(scroll.availableWidth - 16 * screenScaleFactor) }
        }
        Column
        {
            id: foot
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: win.gap }
            spacing: UM.Theme.getSize("narrow_margin").height
            Rectangle { width: parent.width; height: 1; color: UM.Theme.getColor("lining") }
            Row
            {
                spacing: win.gap
                visible: panel.caddy.apply !== undefined && panel.caddy.apply !== "" || (panel.caddy.cancel || "") !== ""
                Cura.PrimaryButton
                {
                    objectName: "caddyApply"
                    visible: panel.caddy.apply !== undefined && panel.caddy.apply !== ""
                    text: panel.caddy.apply || ""
                    onClicked: { keys.forceActiveFocus(); panel.send("apply=1") }
                }
                Cura.SecondaryButton
                {
                    objectName: "caddyCancel"
                    visible: (panel.caddy.cancel || "") !== ""
                    text: panel.caddy.cancel || ""
                    onClicked: panel.send("cancel=1")
                }
            }
            UM.Label { width: parent.width; elide: Text.ElideRight; text: panel.version; font: UM.Theme.getFont("small"); color: UM.Theme.getColor("text_medium") }
        }
    }
}

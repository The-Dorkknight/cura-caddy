// Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
// Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
// Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
// Small panel beside the tool-bar icon: a way back to the control panel window after closing it.
import QtQuick 2.15

import UM 1.5 as UM
import Cura 1.1 as Cura

Item
{
    width: button.width
    height: button.height
    // Cura before 5.7 or so has the tool functions on UM.ActiveTool instead
    readonly property var host: UM.Controller.triggerAction ? UM.Controller : UM.ActiveTool

    Cura.SecondaryButton
    {
        id: button
        objectName: "openPanel"
        text: "Open control panel"
        onClicked: host.triggerAction("openPanel")
    }
}

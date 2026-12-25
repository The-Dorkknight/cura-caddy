// Copyright (c) 2026 Matthew Armstrong (https://github.com/The-Dorkknight)
// Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
// Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.

import QtQuick 2.15
import QtQuick.Controls 2.15

import UM 1.5 as UM
import Cura 1.1 as Cura

Item
{
    id: base
    width: column.width
    height: column.height

    // panel is CaddyWindow.py
    property var st: panel.caddy
    property int panelWidth: 320
    readonly property int gap: UM.Theme.getSize("narrow_margin").width
    readonly property int labelWidth: Math.round(panelWidth * 0.26)
    readonly property int fieldWidth: Math.round(panelWidth * 0.23)

    function v(name, fallback) { return (st === undefined || st === null || st[name] === undefined) ? fallback : st[name] }
    function send(name, value) { panel.send(name + "=" + value) }
    readonly property string mode: v("mode", "resize")

    function numbers(item)
    {
        var out = []
        for (var i = 0; i < item.children.length; i++)
        {
            var c = item.children[i]
            if (!c.visible) continue
            if (c.isNumber === true) { if (c.enabled) out.push(c) }
            else out = out.concat(numbers(c))
        }
        return out
    }
    // "next", "previous" or the key of a number box
    function focusField(which)
    {
        var all = numbers(column), at = -1
        for (var i = 0; i < all.length; i++) if ((which === "next" || which === "previous") ? all[i].activeFocus : which === all[i].key) at = i
        if (all.length === 0) return
        if (which === "next") at = (at + 1) % all.length
        else if (which === "previous") at = at <= 0 ? all.length - 1 : at - 1
        else if (at < 0) return
        var f = all[at]
        f.forceActiveFocus(Qt.TabFocusReason)
        f.selectAll()
        var flick = base.parent
        while (flick && flick.contentY === undefined) flick = flick.parent
        if (flick)
        {
            var y = f.mapToItem(base, 0, 0).y
            if (y < flick.contentY) flick.contentY = y
            else if (y + f.height > flick.contentY + flick.height) flick.contentY = y + f.height - flick.height
        }
    }
    Connections { target: panel; function onFocusWanted(which) { base.focusField(which) } }

    component ModeButton: Cura.SecondaryButton
    {
        property string key
        width: Math.floor((base.panelWidth - 4 * base.gap) * (key === "pushpull" ? 0.26 : 0.185))
        height: UM.Theme.getSize("setting_control").height + base.gap
        leftPadding: 2
        rightPadding: 2
        fixedWidthMode: true
        textFont: base.mode === key ? UM.Theme.getFont("medium_bold") : UM.Theme.getFont("medium")
        color: base.mode === key ? UM.Theme.getColor("primary_button") : UM.Theme.getColor("secondary_button")
        textColor: base.mode === key ? UM.Theme.getColor("primary_button_text") : UM.Theme.getColor("secondary_button_text")
        hoverColor: base.mode === key ? UM.Theme.getColor("primary_button_hover") : UM.Theme.getColor("secondary_button_hover")
        textHoverColor: textColor
        onClicked: base.send("mode", key)
    }

    component NumField: Cura.TextField
    {
        id: field
        property string key
        readonly property bool isNumber: true
        property real value: base.v(key, 0)
        Keys.onTabPressed: base.focusField("next")
        Keys.onBacktabPressed: base.focusField("previous")
        Keys.onPressed: (event) => { if (event.key === Qt.Key_E && event.modifiers === Qt.NoModifier) { event.accepted = true; panel.send("extrude=1") } }
        width: base.fieldWidth
        height: UM.Theme.getSize("setting_control").height
        objectName: "caddy_" + key
        selectByMouse: true
        property bool typed: false         // only what was typed here is sent: the number can change under the cursor
        function show() { text = String(Math.round(value * 100) / 100); typed = false }
        onTextEdited: typed = true
        onValueChanged: if (!activeFocus || !typed) show()
        onActiveFocusChanged: if (!activeFocus) { show(); deselect() }
        Component.onCompleted: show()
        onEditingFinished:
        {
            if (!typed) return
            typed = false
            var n = parseFloat(text.replace(",", "."))
            if (!isNaN(n) && Math.abs(n - value) > 0.001) base.send(key, n)
        }
    }

    component Choice: Cura.RadioButton
    {
        property string key
        property string value
        checked: String(base.v(key, "")) === value
        onClicked: base.send(key, value)
    }

    component Tick: UM.CheckBox
    {
        property string key
        checked: base.v(key, false) === true
        onClicked: base.send(key, checked ? "true" : "false")
    }

    component Label: UM.Label
    {
        width: base.labelWidth
        height: UM.Theme.getSize("setting_control").height
        verticalAlignment: Text.AlignVCenter
    }

    component Action: Cura.SecondaryButton
    {
        height: UM.Theme.getSize("setting_control").height + base.gap
    }

    Column
    {
        id: column
        width: base.panelWidth
        spacing: base.gap

        Row
        {
            spacing: base.gap
            ModeButton { key: "resize"; text: "Resize"; objectName: "caddyMode_resize" }
            ModeButton { key: "sketch"; text: "Sketch"; objectName: "caddyMode_sketch" }
            ModeButton { key: "pushpull"; text: "Push/Pull"; objectName: "caddyMode_pushpull" }
            ModeButton { key: "edge"; text: "Edge"; objectName: "caddyMode_edge" }
            ModeButton { key: "plane"; text: "Plane"; objectName: "caddyMode_plane" }
        }

        UM.Label
        {
            width: parent.width
            wrapMode: Text.WordWrap
            font: UM.Theme.getFont("medium_bold")
            text: base.v("hint", "")
        }

        // ------------------------------------------------------------ resize
        Column
        {
            visible: base.mode === "resize" && base.v("hasNode", false)
            spacing: base.gap

            Repeater
            {
                model: [
                    { axis: "X", names: ["Left", "Centre", "Right"] },
                    { axis: "Y", names: ["Front", "Centre", "Back"] },
                    { axis: "Z", names: ["Bottom", "Centre", "Top"] }
                ]
                Row
                {
                    spacing: base.gap
                    Label { text: modelData.axis; width: Math.round(base.panelWidth * 0.06) }
                    NumField { key: "size" + modelData.axis; width: Math.round(base.panelWidth * 0.3) }
                    Label { text: "keep"; width: Math.round(base.panelWidth * 0.13) }
                    Cura.ComboBox
                    {
                        width: Math.round(base.panelWidth * 0.35)
                        height: UM.Theme.getSize("setting_control").height
                        textRole: "text"
                        model: [{ text: modelData.names[0] }, { text: modelData.names[1] }, { text: modelData.names[2] }]
                        currentIndex: base.v("anchor" + modelData.axis, 0)
                        onActivated: base.send("anchor" + modelData.axis, index)
                    }
                }
            }
            Row
            {
                spacing: UM.Theme.getSize("default_margin").width
                Choice { key: "stretch"; value: "false"; text: "Scale" }
                Choice { key: "stretch"; value: "true"; text: "Stretch (holes keep size)"; objectName: "caddyStretch" }
            }
            Tick { key: "proportional"; text: "Keep proportions" }
            UM.Label { width: base.panelWidth; wrapMode: Text.WordWrap; text: "Sizes are mm. Drags snap to 1 mm; hold Shift for 0.1 mm." }
        }

        // ------------------------------------------------------------ sketch
        Column
        {
            visible: base.mode === "sketch"
            spacing: base.gap

            Grid
            {
                columns: 3
                spacing: UM.Theme.getSize("default_margin").width
                Choice { key: "shape"; value: "rect"; text: "Rectangle" }
                Choice { key: "shape"; value: "circle"; text: "Circle" }
                Choice { key: "shape"; value: "slot"; text: "Slot" }
                Choice { key: "shape"; value: "hex"; text: "Hexagon" }
                Choice { key: "shape"; value: "poly"; text: "Free" }
            }
            Tick { key: "turn"; text: "Turn to face the sketch"; visible: !base.v("sketch", false); objectName: "caddyTurn" }
            Tick { key: "snap"; text: "Snap to edges and centres"; visible: !base.v("sketch", false); objectName: "caddySnap" }
            Tick { key: "ghosts"; text: "Show fused sketches"; visible: !base.v("sketch", false) && base.v("ghostCount", 0) > 0; objectName: "caddyGhosts" }
            Action
            {
                objectName: "caddyView"
                visible: base.v("sketchFace", false)
                text: base.v("flat", false) ? "3D view" : "Look straight at it"
                onClicked: base.send("view", base.v("flat", false) ? "3d" : "flat")
            }
            Action
            {
                visible: !base.v("sketchFace", false) && !base.v("newBody", false) && base.v("hasNode", false)
                text: "New body on the build plate"
                onClicked: base.send("newBody", "1")
            }
            Column
            {
                visible: base.v("sketch", false)
                spacing: base.gap
                Row
                {
                    spacing: base.gap
                    Label { text: (base.v("shape", "") === "circle" || base.v("shape", "") === "hex") ? "Diameter" : "Width" }
                    NumField { key: "w" }
                    Label { text: "Height"; visible: hField.visible; width: Math.round(base.panelWidth * 0.17) }
                    NumField { id: hField; key: "h"; visible: base.v("shape", "") !== "circle" && base.v("shape", "") !== "hex" }
                }
                Row
                {
                    spacing: base.gap
                    visible: !base.v("dims", false)
                    Label { text: "Offset X" }
                    NumField { key: "x" }
                    Label { text: "Offset Y"; width: Math.round(base.panelWidth * 0.17) }
                    NumField { key: "y" }
                }
                UM.Label { visible: base.v("dims", false); text: "Distance from the edges" }
                Repeater
                {
                    model: ["X", "Y"]
                    Row
                    {
                        spacing: base.gap
                        visible: base.v("dims", false)
                        Label { text: base.v("names", ["", "", "", ""])[index * 2] }
                        NumField { key: "dimLo" + modelData }
                        Label { text: base.v("names", ["", "", "", ""])[index * 2 + 1]; width: Math.round(base.panelWidth * 0.17) }
                        NumField { key: "dimHi" + modelData }
                    }
                }
                Row
                {
                    spacing: base.gap
                    visible: base.v("ref", "") === "edge"
                    Label { text: "Picked edge" }
                    NumField { key: "refD" }
                }
                Row
                {
                    spacing: base.gap
                    visible: base.v("ref", "") === "centre"
                    Label { text: "Centre X" }
                    NumField { key: "refX" }
                    Label { text: "Y"; width: Math.round(base.panelWidth * 0.05) }
                    NumField { key: "refY" }
                }
                Row
                {
                    spacing: base.gap
                    visible: base.v("dims", false)
                    Action
                    {
                        objectName: "caddyPickRef"
                        text: base.v("ref", "") === "" ? "Measure from..." : "Measure from edges"
                        onClicked: base.send(base.v("ref", "") === "" ? "pickRef" : "clearRef", "1")
                    }
                    Action { text: "Centre on face"; objectName: "caddyMiddle"; onClicked: base.send("middle", "1") }
                }
                Tick { key: "toCentre"; text: "Measure to the middle of the shape"; visible: base.v("dims", false) }
                Row
                {
                    spacing: base.gap
                    visible: base.v("shape", "") === "rect"
                    Label { text: "Corners R" }
                    NumField { key: "r" }
                }
                Row
                {
                    spacing: base.gap
                    Label { text: "Depth" }
                    NumField { key: "depth"; enabled: !base.v("through", false) }
                    Tick { key: "through"; text: "Through all"; visible: base.v("onPart", false) && !base.v("add", false) }
                }
                Row
                {
                    visible: base.v("onPart", false) && !base.v("editing", false)
                    spacing: UM.Theme.getSize("default_margin").width
                    Choice { key: "op"; value: "cut"; text: "Cut"; checked: !base.v("add", false) }
                    Choice { key: "op"; value: "join"; text: "Add"; checked: base.v("add", false) }
                }
                Row
                {
                    visible: base.v("onPart", false)
                    spacing: UM.Theme.getSize("default_margin").width
                    Choice { key: "fuse"; value: "false"; text: "Live volume" }
                    Choice { key: "fuse"; value: "true"; text: "Fuse"; objectName: "caddyFuse" }
                }
                UM.Label
                {
                    width: base.panelWidth
                    wrapMode: Text.WordWrap
                    visible: base.v("onPart", false) && base.v("add", false) && !base.v("fuse", false)
                    text: "Fuse gives a stronger joint than a live added volume."
                }
            }
            Action
            {
                objectName: "caddyFuseAll"
                visible: base.v("volumes", 0) > 0
                text: "FUSE ALL (" + base.v("volumes", 0) + " live)"
                onClicked: base.send("fuseAll", "1")
            }
        }

        // ------------------------------------------------------------ push / pull
        Column
        {
            visible: base.mode === "pushpull" && base.v("pick", false)
            spacing: base.gap
            UM.Label { text: base.v("pickLabel", "") }
            Row
            {
                spacing: base.gap
                Label { text: base.v("cylinder", false) ? "Diameter" : "Distance" }
                NumField { key: "diameter"; visible: base.v("cylinder", false) }
                NumField { key: "dist"; visible: !base.v("cylinder", false) }
                Label { text: base.v("cylinder", false) ? "mm" : "mm (- pushes in)"; width: base.fieldWidth * 1.4 }
            }
        }

        // ------------------------------------------------------------ edge
        Column
        {
            visible: base.mode === "edge" && base.v("hasNode", false)
            spacing: base.gap
            UM.Label { text: base.v("edgeLabel", ""); visible: text !== "" }
            Row
            {
                spacing: UM.Theme.getSize("default_margin").width
                Choice { key: "kind"; value: "chamfer"; text: "Chamfer" }
                Choice { key: "kind"; value: "fillet"; text: "Fillet" }
            }
            Row
            {
                spacing: base.gap
                Label { text: "Size (mm)" }
                NumField { key: "size" }
            }
            Tick { key: "whole"; text: "Whole loop round the face" }
        }

        // ------------------------------------------------------------ plane: view and cut
        Column
        {
            visible: base.mode === "plane" && base.v("plane", false)
            spacing: base.gap
            Row
            {
                spacing: UM.Theme.getSize("default_margin").width
                Choice { key: "axis"; value: "x"; text: "X" }
                Choice { key: "axis"; value: "y"; text: "Y" }
                Choice { key: "axis"; value: "z"; text: "Z" }
                Choice { key: "axis"; value: "face"; text: "Clicked face"; enabled: checked; visible: !base.v("preview", false) || checked }
            }
            Row
            {
                spacing: base.gap
                Label { text: base.v("axis", "") === "face" ? "Depth" : "Position" }
                NumField { key: "pos" }
                Label { text: "mm"; width: Math.round(base.panelWidth * 0.1) }
                Action { text: "Flip side"; objectName: "caddyFlip"; onClicked: base.send("flip", "1") }
            }
            Row
            {
                spacing: base.gap
                Label { text: "Tilt" }
                NumField { key: "tiltA" }
                NumField { key: "tiltB" }
                Label { text: "degrees" }
            }
            Tick { key: "section"; text: "Section view (stays on in other modes)"; objectName: "caddySection" }
            Row
            {
                visible: !base.v("preview", false)
                spacing: UM.Theme.getSize("default_margin").width
                Choice { key: "keep"; value: "both"; text: "Keep both halves" }
                Choice { key: "keep"; value: "shown"; text: "Shown side" }
            }
            Tick { key: "lay"; text: "Lay the cut face on the plate"; visible: !base.v("preview", false) }
        }

        Tick
        {
            visible: base.mode !== "plane" && base.v("sectionOn", false)
            key: "section"
            text: "Section view"
        }

        UM.Label
        {
            width: parent.width
            wrapMode: Text.WordWrap
            visible: text !== ""
            text: base.v("note", "")
        }
        UM.Label
        {
            width: parent.width
            wrapMode: Text.WordWrap
            visible: text !== ""
            color: UM.Theme.getColor("error")
            text: base.v("error", "")
        }
        UM.Label
        {
            width: parent.width
            wrapMode: Text.WordWrap
            visible: text !== "" && base.mode !== "resize"
            color: UM.Theme.getColor("error")
            text: base.v("noSolid", "")
        }
        Rectangle { width: parent.width; height: 1; color: UM.Theme.getColor("lining") }
        Row
        {
            spacing: UM.Theme.getSize("default_margin").width
            Label { text: "STEP detail" }
            Choice { key: "stepDetail"; value: "normal"; text: "Normal" }
            Choice { key: "stepDetail"; value: "fine"; text: "Fine" }
        }
        Tick { key: "notes"; text: "Keep CAD notes in 3MF files"; objectName: "caddyNotes" }
        Label
        {
            width: parent.width
            wrapMode: Text.WordWrap
            visible: base.v("notes", false) && base.v("notesText", "") !== ""
            text: base.v("notesText", "")
            objectName: "caddyNotesText"
        }
        Action
        {
            objectName: "caddyRevive"
            visible: base.v("live", 0) > 0
            text: "Make " + base.v("live", 0) + (base.v("live", 0) === 1 ? " sketch" : " sketches") + " editable again"
            onClicked: base.send("revive", "1")
        }
        Action
        {
            objectName: "caddyExport"
            visible: base.v("hasNode", false)
            text: "Export 3MF for any slicer..."
            onClicked: base.send("export3mf", "1")
        }
    }
}

pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic

Window {
    id: desk
    title: "Gentrix Lab"
    flags: Qt.Window | Qt.FramelessWindowHint
    x: 0; y: 0
    width: 1000; minimumWidth: 1000; maximumWidth: 1000
    height: 640; minimumHeight: 640; maximumHeight: 640
    color: "#0d1110"
    visible: true

    property bool iris: false
    property bool inbox: false
    property bool wide: false
    property bool parked: false
    property bool second: false
    property int step: 0
    readonly property color panel: "#161c1a"
    readonly property color edge: "#303b36"
    readonly property color ink: "#f3f7f5"
    readonly property color muted: "#a0b1a9"
    readonly property color gray: "#52615b"
    readonly property color accent: iris ? "#bc92ff" : "#45e594"
    readonly property color selection: iris ? "#322741" : "#18372a"

    Shortcut { sequence: "J"; onActivated: desk.second = !desk.second }
    Shortcut { sequence: "K"; onActivated: desk.step = (desk.step + 1) % 16 }

    component Line: Text {
        required property int cy
        y: cy - 16
        height: 32
        verticalAlignment: Text.AlignVCenter
        color: desk.ink
        font.family: "Noto Sans"
        font.pixelSize: 15
    }
    component Heading: Line { font.bold: true }
    component Caption: Heading { font.pixelSize: 12; color: desk.muted }
    component Code: Line { font.family: "Noto Sans Mono"; font.pixelSize: 14; color: desk.accent }
    component ActionButton: Button {
        id: control
        property color ink: desk.ink
        width: 128; height: 40
        contentItem: Text {
            text: control.text
            font.family: "Noto Sans"; font.pixelSize: 14; font.bold: true
            color: control.ink
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle {
            color: control.down ? desk.gray : control.hovered ? "#405049" : desk.edge
            radius: 6
            border.width: control.visualFocus ? 2 : 0
            border.color: desk.accent
        }
    }

    Rectangle {
        width: 219; height: 640; color: desk.panel
        Rectangle { x: 219; width: 1; height: 640; color: desk.edge }
        Rectangle { x: 22; y: 28; width: 8; height: 16; color: desk.accent; radius: 2 }
        Rectangle { x: 34; y: 21; width: 8; height: 23; color: desk.accent; radius: 2 }
        Heading { x: 54; cy: 34; text: "Gentrix"; font.pixelSize: 23 }
        Caption { x: 22; cy: 83; text: "SPACES" }
        Line { x: 22; cy: 115; text: "Laptop"; font.pixelSize: 14; color: desk.muted }
        Rectangle { x: 14; y: 134; width: 191; height: 36; color: desk.accent; radius: 6 }
        Heading { x: 42; cy: 152; text: "Gentrix"; color: desk.color }
        Line { x: 22; cy: 201; text: "Studio"; font.pixelSize: 14; color: desk.muted }
        Heading { x: 42; cy: 236; text: "DefraDB" }
        Rectangle { x: 18; y: 275; width: 183; height: 1; color: desk.edge }
        Caption { x: 22; cy: 320; text: "AGENTS" }
        ActionButton {
            x: 125; y: 302; width: 80; height: 36
            text: desk.inbox ? "Tree" : "Inbox"; ink: desk.accent
            onClicked: desk.inbox = !desk.inbox
        }
        Item {
            visible: !desk.inbox
            Heading { x: 22; cy: 373; text: "Gents"; font.pixelSize: 16 }
            Rectangle { x: 29; y: 393; width: 1; height: 62; color: desk.gray }
            Rectangle { x: 30; y: 414; width: 12; height: 1; color: desk.gray }
            Rectangle { x: 30; y: 454; width: 12; height: 1; color: desk.gray }
            Line { x: 54; cy: 414; text: "Codex" }
            Line { x: 54; cy: 454; text: "OMP" }
            Rectangle { x: 179; y: 410; width: 8; height: 8; color: desk.accent; radius: 4 }
        }
        Item {
            visible: desk.inbox
            Rectangle { x: 14; y: 355; width: 191; height: 73; color: desk.selection; radius: 6 }
            Heading { x: 26; cy: 377; text: "Codex needs you"; color: desk.accent }
            Line { x: 26; cy: 405; text: "Gents  /  Laptop"; font.pixelSize: 14 }
            Line { x: 26; cy: 457; text: "OMP is ready"; font.pixelSize: 14; color: desk.muted }
        }
        Rectangle { x: 22; y: 589; width: 8; height: 8; color: desk.accent; radius: 4 }
        Line { x: 41; cy: 593; text: "Local session"; font.pixelSize: 14; color: desk.muted }
    }

    Rectangle { x: 246; y: 25; width: desk.wide ? 25 : 18; height: 21; color: desk.accent; radius: 3 }
    Rectangle { x: desk.wide ? 275 : 268; y: 25; width: desk.wide ? 11 : 18; height: 21; color: desk.gray; radius: 3 }
    Heading { x: 303; cy: 36; text: "Design"; font.pixelSize: 16; color: desk.accent }
    Line { x: 414; cy: 36; text: "Review"; font.pixelSize: 16; color: desk.muted }
    Rectangle { x: 220; y: 71; width: 780; height: 1; color: desk.edge }
    Rectangle { x: 246; y: 69; width: 119; height: 3; color: desk.accent }
    ActionButton {
        x: 837; y: 16; text: desk.iris ? "Iris" : "Source"; ink: desk.accent
        onClicked: desk.iris = !desk.iris
    }

    Rectangle {
        visible: desk.parked
        x: 248; y: 182; width: 724; height: 202; color: desk.panel; radius: 10
        Caption { x: 32; cy: 41; text: "PARKED TABS"; color: desk.accent }
        Heading { x: 32; cy: 88; text: "Design"; font.pixelSize: 25 }
        Line { x: 32; cy: 136; text: "Terminal and Gents are parked together."; font.pixelSize: 16; color: desk.muted }
    }
    Item {
        x: 220; y: 72; width: 780; height: 473
        visible: !desk.parked
        Item {
            id: terminal
            width: desk.wide ? 530 : 390; height: parent.height
            Code { x: 24; cy: 30; text: "01" }
            Heading { x: 58; cy: 30; text: "Terminal"; font.pixelSize: 17 }
            Code { x: 24; cy: 108; text: "$ cargo test"; font.pixelSize: 17; color: desk.ink }
            Code { x: 24; cy: 150; text: "running 32 tests"; font.pixelSize: 15; color: desk.muted }
            Code { x: 24; cy: 181; text: "32 passed"; font.pixelSize: 16 }
            Code { x: 24; cy: 228; text: "$ _"; font.pixelSize: 17; color: desk.ink }
            Rectangle { x: desk.second ? 66 : 56; y: 219; width: 9; height: 20; color: desk.accent }
        }
        Rectangle {
            x: terminal.width; width: parent.width - x; height: parent.height
            color: desk.panel
            Rectangle { width: 1; height: parent.height; color: desk.edge }
            Code { x: 23; cy: 30; text: "02" }
            Heading { x: 57; cy: 30; text: "Gents"; font.pixelSize: 17 }
            Caption { x: 23; cy: 106; text: "CODEX"; color: desk.accent }
            Heading { x: 23; cy: 141; text: "Review the change"; font.pixelSize: 18 }
            Line { x: 23; cy: 170; text: "Two checks are ready."; font.pixelSize: 14; color: desk.muted }
            Repeater {
                model: ["File changes", "Test results"]
                delegate: Rectangle {
                    id: row
                    required property int index
                    required property string modelData
                    readonly property bool selected: desk.second === (index === 1)
                    x: 19; y: 208 + 54 * index; width: parent.width - 38; height: 44; radius: 5
                    color: selected ? desk.selection : desk.color
                    Rectangle { visible: row.selected; y: 7; width: 3; height: 30; color: desk.accent }
                    Heading { x: 17; cy: 22; text: row.modelData; font.pixelSize: 14; color: row.selected ? desk.accent : desk.muted }
                }
            }
        }
        Rectangle { y: 59; width: parent.width; height: 1; color: desk.edge }
    }
    Rectangle { x: 220; y: 545; width: 780; height: 1; color: desk.edge }
    ActionButton { x: 246; y: 573; text: "Resize"; onClicked: desk.wide = !desk.wide }
    Code { x: 392; cy: 593; text: desk.wide ? "68:32" : "50:50"; color: desk.muted }
    ActionButton { x: 456; y: 573; text: desk.parked ? "Recover" : "Park tab"; onClicked: desk.parked = !desk.parked }
    Rectangle { x: 615 + 14 * desk.step; y: 582; width: 10; height: 20; color: desk.accent }
    Rectangle { x: 874; y: 576; width: 82; height: 32; color: desk.second ? desk.gray : desk.accent }
}

import QtQuick

Rectangle {
    width: 960; height: 644; color: "#0c1411"
    component Stripe: Rectangle {
        required property string label
        property color ink: "#dbe8e1"
        width: 960; color: "#0c1411"
        Text {
            anchors.left: parent.left; anchors.leftMargin: 22
            anchors.verticalCenter: parent.verticalCenter
            color: parent.ink; text: parent.label; textFormat: Text.PlainText
            font.family: "DejaVu Sans Mono"; font.pixelSize: 16
            renderType: Text.NativeRendering
        }
    }
    Column {
        visible: page.length > 0
        Stripe { label: page[1] || ""; height: 64; ink: "#55ed9d" }
        Stripe { label: page[2] || ""; height: 42; color: "#17231e"; ink: "#abc8bb" }
        Repeater {
            model: page.slice(4, 16)
            Stripe {
                required property int index
                required property string modelData
                readonly property bool current: Number(page[0]) === index
                height: 36; label: modelData
                color: current ? "#41e58c" : "#0c1411"
                ink: current ? "#08170e" : "#dbe8e1"
                Accessible.role: Accessible.Row; Accessible.name: label; Accessible.selected: current
            }
        }
        Stripe { label: page[3] || ""; height: 54; color: "#1a201b"; ink: "#ffd68a" }
        Stripe { label: page[16] || "↑↓  Select      PgUp / PgDn  Browse      V  Change view      Enter  Pin selection"; height: 52; ink: "#9ec6b2" }
    }
    Image { x: 618; y: 122; cache: false; source: page[17] || "" }
}

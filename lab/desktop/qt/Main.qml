pragma ComponentBehavior: Bound
import QtQuick
import QtWebEngine

Window {
    id: root
    required property QtObject host
    required property string directory
    required property string origin
    flags: Qt.Window | Qt.FramelessWindowHint
    x: 0; y: 0
    width: 1100; minimumWidth: 1100; maximumWidth: 1100
    height: 680; minimumHeight: 680; maximumHeight: 680
    color: "#101413"
    visible: true

    component Pane: WebEngineView {
        id: pane
        required property string route
        WebEngineProfilePrototype {
            id: store
            storageName: pane.route
            persistentStoragePath: root.directory + "/" + pane.route
            cachePath: root.directory + "/" + pane.route + "-cache"
        }
        // The prototype must finish initialization before instance() can supply a profile.
        Component.onCompleted: {
            const session = store.instance()
            if (!session) {
                console.error("Cannot create profile for", route)
                Qt.exit(1)
                return
            }
            profile = session
            url = root.origin + "/" + route
        }
    }

    Item {
        id: pages
        width: parent.width; height: 480
        Loader {
            id: left
            width: 550; height: parent.height
            active: false
            sourceComponent: Pane { route: "work" }
        }
        Loader {
            id: right
            x: left.width; width: parent.width - x; height: parent.height
            active: left.active
            sourceComponent: Pane { route: "review" }
        }
    }

    Rectangle {
        id: overlay
        x: 400; y: 175; width: 300; height: 80
        color: "#41e58c"
        visible: false
        Text {
            anchors.centerIn: parent
            text: "Search across panes"
            color: "#101413"
            font.pixelSize: 16
            font.bold: true
        }
        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.AllButtons
            onClicked: root.host.report("blocked")
            onWheel: wheel => wheel.accepted = true
        }
    }

    Text {
        id: terminal
        y: pages.height; width: parent.width; height: parent.height - y
        padding: 12
        color: "#41e58c"
        font.family: "monospace"
        font.pixelSize: 16
        lineHeightMode: Text.FixedHeight
        lineHeight: 22
        textFormat: Text.PlainText
        clip: true
    }

    Connections {
        target: root.host
        function onCommand(line) {
            if (line.startsWith("grid ")) {
                terminal.text = line.slice(5).replace(/\|/g, "\n")
                root.host.report("grid")
                return
            }
            if (line.startsWith("split ")) {
                left.width = Number(line.slice(6))
                root.host.report("split")
                return
            }
            switch (line) {
            case "open": left.active = true; break
            case "split": left.width = 650; break
            case "overlay": overlay.visible = true; break
            case "clear": overlay.visible = false; break
            case "park": pages.visible = false; break
            case "recover": pages.visible = true; break
            case "act": left.item.runJavaScript("window.trialAction()"); break
            case "quit": Qt.quit(); break
            default: console.warn("Unknown command:", line); return
            }
            root.host.report(line)
        }
    }
}

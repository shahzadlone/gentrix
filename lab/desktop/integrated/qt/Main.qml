pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Templates as T
import QtWebEngine
import Gentrix

Window {
    id: root
    required property QtObject host
    required property string directory
    required property string origin
    required property bool directResize
    title: "Gentrix · Studio"
    flags: Qt.Window | Qt.FramelessWindowHint
    x: 0; y: 0; width: 1344; height: 900
    color: "#090e0b"
    visible: true

    readonly property color mint: "#41e58c"
    readonly property color blue: "#76b7ff"
    readonly property color ink: "#e4eee8"
    readonly property color muted: "#98aba0"
    readonly property color line: "#25322b"
    readonly property int initialSplit: 550
    property int split: initialSplit
    property int selected: 0
    property bool inbox: false
    property bool parked: false
    readonly property TerminalInput current: selected === 0 ? shell : codex
    readonly property color accent: selected === 0 ? mint : blue

    function selectSession(index: int) {
        selected = index
        current.forceActiveFocus()
        host.report("event terminal " + index)
    }

    function inboxGroup(index: int): string {
        if (parked) return "PARKED"
        if (selected !== index) return "BACKGROUND"
        return current.activeFocus ? "KEYBOARD FOCUS" : "IN VIEW"
    }
    Component.onCompleted: {
        requestActivate()
        shell.forceActiveFocus()
        host.report("ready")
    }
    Connections {
        target: root.host
        function onGrid(session, column, row, text) {
            const pane = session === 0 ? shell : codex
            pane.column = column
            pane.row = row
            pane.snapshot = text
        }
    }

    component Label: Text {
        font.pixelSize: 14
        textFormat: Text.PlainText
        color: root.ink
        verticalAlignment: Text.AlignVCenter
    }
    component Caption: Label {
        font.pixelSize: 11
        font.weight: Font.DemiBold
        font.letterSpacing: 1.1
        color: root.muted
    }
    component LayoutMap: Item {
        Accessible.role: Accessible.Graphic
        Accessible.name: "Work and Review above " + (root.selected ? "Codex" : "Shell")
        Rectangle {
            id: workBox
            width: Math.round((parent.width - 2) * root.split / 1100)
            height: Math.round(parent.height * 0.54)
            radius: 2; color: "#204832"; border.color: "#47926a"
        }
        Rectangle {
            x: workBox.width + 2; width: parent.width - x; height: workBox.height
            radius: 2; color: "#1e3956"; border.color: "#547fae"
        }
        Rectangle {
            y: workBox.height + 2; width: parent.width; height: parent.height - y
            radius: 2; color: root.accent
        }
    }
    component Action: T.Button {
        id: action
        property bool chosen: false
        property color tint: root.mint
        hoverEnabled: true
        Accessible.name: text
        Accessible.selected: chosen
        Keys.onReturnPressed: click()
        background: Rectangle {
            radius: 6
            color: action.down ? "#2b3d32" : action.chosen ? Qt.alpha(action.tint, 0.11)
                : action.hovered ? "#1c2921" : "transparent"
            border.color: action.visualFocus ? root.ink : action.chosen ? Qt.alpha(action.tint, 0.24) : "transparent"
        }
        contentItem: Label {
            text: action.text
            color: action.chosen ? action.tint : action.hovered ? root.ink : root.muted
            font.weight: Font.DemiBold
            font.pixelSize: 13
            horizontalAlignment: Text.AlignHCenter
        }
    }
    component SessionButton: Action {
        id: entry
        required property int number
        property bool inSidebar: false
        width: inSidebar ? 219 - x : 136
        height: inSidebar ? 42 : 34
        chosen: root.selected === number
        enabled: !root.parked
        opacity: enabled ? 1 : 0.55
        tint: number === 0 ? root.mint : root.blue
        text: number === 0 ? "Shell" : "Codex"
        Accessible.name: text + (number === 0 ? " editor" : " CLI")
        onClicked: root.selectSession(number)
        contentItem: Row {
            leftPadding: entry.inSidebar ? 14 : 23
            spacing: 9
            Label {
                height: parent.height; text: entry.number === 0 ? ">_" : "<>"
                color: entry.tint; font.family: "monospace"; font.bold: true
            }
            Label {
                text: entry.text; height: parent.height; font.weight: Font.DemiBold
                color: entry.chosen ? entry.tint : root.ink
            }
            Label {
                visible: entry.inSidebar; height: parent.height
                color: root.muted; font.pixelSize: 13
                text: entry.number === 0 ? "·  editor" : "·  CLI"
            }
        }
    }
    component ViewButton: Action {
        id: view
        required property bool grouped
        width: 102; height: 32; y: 3
        text: grouped ? "Inbox" : "Nested"
        chosen: root.inbox === grouped
        onClicked: {
            root.inbox = grouped
            root.host.report("event inbox " + Number(grouped))
        }
    }

    // Workspace navigator
    Rectangle {
        width: 232; height: parent.height; color: "#0e1511"
        Rectangle { x: 231; width: 1; height: parent.height; color: root.line }
        Image {
            x: 17; y: 18; width: 32; height: 32
            source: "qrc:/weave.png"
            mipmap: true
        }
        Label {
            x: 57; height: 68; text: "Gentrix"; font.pixelSize: 22; font.bold: true
            font.letterSpacing: -0.6
        }
        Rectangle {
            x: 13; y: 72; width: 206; height: 72; radius: 9
            color: "#152019"; border.color: root.line
            LayoutMap { x: 13; y: 20; width: 42; height: 32 }
            Label { x: 69; y: 12; text: "Laptop"; font.pixelSize: 12; color: root.muted }
            Label { x: 69; y: 30; text: "Gentrix"; font.pixelSize: 16; font.weight: Font.DemiBold }
        }
        Label { x: 19; y: 161; height: 30; text: "Agents"; font.pixelSize: 16; font.weight: Font.DemiBold }
        Label { x: 202; y: 161; height: 30; text: "2"; color: root.muted; font.pixelSize: 13 }
        Rectangle {
            x: 10; y: 203; width: 212; height: 38; radius: 8
            color: root.color; border.color: root.line
            ViewButton { x: 3; grouped: false }
            ViewButton { x: 107; grouped: true }
        }
        Caption {
            x: 20; y: 247; height: 20
            text: root.inbox ? root.inboxGroup(0) : "GENTRIX"
        }
        Item {
            visible: !root.inbox; x: 20; y: 270
            Rectangle { width: 1; height: 80; color: root.line }
            Rectangle { y: 20; width: 9; height: 1; color: root.line }
            Rectangle { y: 80; width: 9; height: 1; color: root.line }
        }
        SessionButton { x: root.inbox ? 13 : 32; y: 269; number: 0; inSidebar: true }
        Caption {
            visible: root.inbox && !root.parked; x: 20; y: 309; height: 20
            text: root.inboxGroup(1)
        }
        SessionButton { x: root.inbox ? 13 : 32; y: 329; number: 1; inSidebar: true }
        Rectangle { x: 18; y: 402; width: 196; height: 1; color: root.line }
        Matrix { x: 12; y: 430; width: 208; height: 330; visible: matrixSwitch.checked }
        Rectangle { x: 18; y: 794; width: 196; height: 1; color: root.line }
        T.Switch {
            id: matrixSwitch
            x: 13; y: 817; width: 206; height: 46
            checked: true; hoverEnabled: true
            text: "Matrix"; Accessible.name: "Matrix animation"
            onToggled: root.host.report("event matrix " + Number(checked))
            background: Rectangle {
                radius: 6; color: matrixSwitch.hovered ? "#1c2921" : "transparent"
                border.color: matrixSwitch.visualFocus ? root.ink : "transparent"
            }
            contentItem: Label { leftPadding: 9; text: matrixSwitch.text; font.weight: Font.Medium }
            indicator: Rectangle {
                x: 160; y: 13; width: 37; height: 20; radius: 10
                color: matrixSwitch.checked ? root.mint : "#435349"
                Rectangle {
                    x: matrixSwitch.checked ? 20 : 3; y: 3; width: 14; height: 14; radius: 7
                    color: matrixSwitch.checked ? "#0c2c1b" : root.ink
                }
            }
        }
    }

    // Studio tab and parking control stay outside the hidden, disabled subtree.
    Rectangle {
        x: 232; width: parent.width - x; height: 60; color: "#0e1511"
        Rectangle { y: 59; width: parent.width; height: 1; color: root.line }
        Rectangle {
            x: 8; y: 7; width: 277; height: 46; radius: 7
            color: "#16211b"; border.color: "#2d4536"
            LayoutMap { x: 12; y: 10; width: 39; height: 26 }
            Label { x: 65; height: parent.height; text: "Studio"; font.weight: Font.DemiBold }
            Label {
                x: 124; height: parent.height; color: root.muted; font.pixelSize: 12
                text: root.parked ? "Parked" : "Work / Review / " + (root.selected ? "Codex" : "Shell")
            }
        }
        Action {
            id: park
            x: 958; y: 11; width: 120; height: 38
            text: root.parked ? "Recover" : "Park"
            chosen: true
            onClicked: {
                forceActiveFocus()
                root.parked = !root.parked
                root.host.report("event park " + Number(root.parked))
            }
        }
    }
    Rectangle {
        visible: root.parked
        x: 608; y: 381; width: 360; height: 180; radius: 12
        color: "#121c16"; border.color: root.line
        LayoutMap { x: 149; y: 26; width: 62; height: 42 }
        Label {
            anchors.horizontalCenter: parent.horizontalCenter; y: 85
            text: "Studio is parked"; font.pixelSize: 19; font.weight: Font.DemiBold
        }
        Label {
            anchors.horizontalCenter: parent.horizontalCenter; y: 123
            text: "Select Recover to return to your panes."; color: root.muted
        }
    }

    component Guest: WebEngineView {
        id: guest
        required property string route
        height: parent.height
        backgroundColor: root.color
        settings.focusOnNavigationEnabled: false
        Accessible.name: route === "work" ? "Work browser" : "Review browser"
        onPermissionRequested: request => request.deny()
        WebEngineProfilePrototype {
            id: store
            storageName: guest.route
            persistentStoragePath: root.directory + "/" + guest.route
            cachePath: root.directory + "/" + guest.route + "-cache"
        }
        Component.onCompleted: {
            const session = store.instance()
            if (!session) {
                console.error("Could not create browser profile for", route)
                Qt.exit(1)
                return
            }
            profile = session
            url = root.origin + "/" + route
        }
    }
    component Surface: TerminalInput {
        id: surface
        property int column: 0
        property int row: 0
        property string snapshot
        readonly property int pitch: 21
        x: 1; y: 43; width: parent.width - 2; height: parent.height - y - 1
        visible: root.selected === session
        enabled: visible
        clip: true
        Accessible.role: Accessible.EditableText
        Accessible.name: session === 0 ? "Shell terminal" : "Codex terminal"
        Accessible.description: snapshot
        cursorArea: Qt.rect(grid.x + Math.round(column * metrics.advanceWidth), grid.y + row * pitch,
                            Math.ceil(metrics.advanceWidth), pitch)
        TextMetrics { id: metrics; font: grid.font; text: "0" }
        Rectangle {
            x: surface.cursorArea.x; y: surface.cursorArea.y
            width: surface.cursorArea.width; height: surface.cursorArea.height
            border.color: root.accent
            color: surface.activeFocus ? Qt.alpha(root.accent, 0.35) : "transparent"
        }
        Text {
            id: grid
            x: 20; y: 19
            font.family: "monospace"; font.pixelSize: 15
            font.kerning: false; font.preferShaping: false
            textFormat: Text.PlainText
            lineHeightMode: Text.FixedHeight; lineHeight: surface.pitch
            color: root.ink
            text: surface.snapshot
            Accessible.role: Accessible.StaticText
            Accessible.name: text
        }
        Rectangle {
            x: Math.min(surface.cursorArea.x, surface.width - width); y: surface.cursorArea.y
            width: preview.width; height: surface.pitch; color: root.accent
            visible: surface.composition.length > 0
            Label { id: preview; text: surface.composition; font: grid.font; color: root.color }
        }
        MouseArea {
            anchors.fill: parent; cursorShape: Qt.IBeamCursor
            onPressed: surface.forceActiveFocus()
        }
    }

    Item {
        x: 240; y: 66; width: 1100; height: 826
        visible: !root.parked
        enabled: visible
        Item {
            id: pages
            width: parent.width; height: 480
            // The divider and maps always follow root.split. Only change the two
            // live viewports on commit, behind one frozen texture per browser.
            readonly property int committed: root.directResize ? root.split : lastCommit
            property int lastCommit: root.initialSplit
            property int frozen: 0
            property int serial: 0
            property int request: 0
            clip: frozen !== 0
            onVisibleChanged: if (!visible && frozen) finish()

            function beginPreview() {
                if (root.directResize) return
                timeout.stop()
                if (!frozen) frozen = committed
            }
            function commit() {
                if (!frozen) return
                timeout.restart()
                advance()
            }
            // Don't clip the source on a press/move/release in one frame.
            // Also serialize reflows: a quick A→B→A must not mistake the
            // original A for the response to the second resize.
            function advance() {
                if (!timeout.running || request || !left.captured || !right.captured) return
                if (committed === root.split) {
                    pendingClick.deliver()
                    finish()
                } else {
                    lastCommit = root.split
                    request = ++serial
                }
            }
            function finish() {
                lastCommit = root.split
                request = 0
                frozen = 0
                timeout.stop()
            }
            // A stalled renderer or a backend without a matching image node
            // must not leave the browser hidden behind a stale preview.
            Timer {
                id: timeout
                interval: 250
                onTriggered: {
                    console.warn("Browser resize preview timed out at split", root.split)
                    pages.finish()
                }
            }
            component BrowserFrame: WebFrame {
                required property string route
                property int presented: 0
                readonly property alias view: browser
                height: pages.height
                // The responsive trial pages fit the viewport. First wait for
                // Chromium's layout, then check what Qt is about to sample.
                request: pages.frozen ? pages.request : -1
                laidOut: Math.round(browser.contentsSize.width) === width
                onReady: ticket => {
                    if (ticket !== pages.request) return
                    presented = ticket
                    if (work.presented === ticket && review.presented === ticket) {
                        pages.request = 0
                        pages.advance()
                    }
                }
                Guest { id: browser; route: parent.route; width: parent.width }
            }
            BrowserFrame { id: work; route: "work"; width: pages.committed }
            BrowserFrame { id: review; route: "review"; x: pages.committed; width: pages.width - x }

            component Still: ShaderEffectSource {
                required property BrowserFrame frame
                required property int originalWidth
                height: pages.height
                visible: pages.frozen !== 0
                sourceItem: visible ? frame.view : null
                sourceRect: Qt.rect(0, 0, originalWidth, height)
                live: false
                smooth: true
                property bool captured: false
                onSourceItemChanged: {
                    captured = false
                    if (sourceItem) scheduleUpdate()
                }
                onScheduledUpdateCompleted: {
                    captured = true
                    pages.advance()
                }
            }
            Still { id: left; frame: work; width: root.split; originalWidth: pages.frozen }
            Still {
                id: right
                frame: review; x: root.split; width: pages.width - x
                originalWidth: pages.width - pages.frozen
            }
            PendingClick {
                id: pendingClick
                anchors.fill: parent
                visible: timeout.running && root.active
            }
            MouseArea {
                id: divider
                property real offset
                x: root.split - 5; width: 11; height: parent.height
                hoverEnabled: true; preventStealing: true; cursorShape: Qt.SplitHCursor
                Accessible.role: Accessible.Splitter
                Accessible.name: "Resize browsers"
                activeFocusOnTab: true
                function resizeTo(value: real) {
                    const width = Math.max(300, Math.min(800, Math.round(value)))
                    if (width !== root.split) {
                        root.split = width
                        root.host.report("event split " + width)
                    }
                }
                function dragTo(mouse) {
                    resizeTo(mapToItem(pages, mouse.x, mouse.y).x - offset)
                }
                function nudge(delta: int) {
                    pages.beginPreview()
                    resizeTo(root.split + delta)
                    if (!pressed) pages.commit()
                }
                Keys.onLeftPressed: nudge(-10)
                Keys.onRightPressed: nudge(10)
                onPressed: mouse => {
                    forceActiveFocus()
                    offset = mouse.x - 5
                    pages.beginPreview()
                }
                onPositionChanged: mouse => { if (pressed) dragTo(mouse) }
                onReleased: mouse => { dragTo(mouse); pages.commit() }
                onCanceled: pages.commit()
                Rectangle {
                    anchors.centerIn: parent; width: 1; height: parent.height
                    color: divider.containsMouse || divider.activeFocus ? root.mint : "#425749"
                }
            }
        }
        Rectangle {
            y: 488; width: parent.width; height: 338; radius: 8
            color: "#0a100d"; border.color: root.current.activeFocus ? Qt.alpha(root.accent, 0.5) : root.line
            Rectangle {
                x: 1; y: 1; width: parent.width - 2; height: 41; radius: 7; color: "#121b16"
                SessionButton { x: 21; y: 3; number: 0 }
                SessionButton { x: 161; y: 3; number: 1 }
                Label {
                    anchors.right: parent.right; anchors.rightMargin: 17; height: parent.height
                    font.pixelSize: 12; color: root.current.activeFocus ? root.accent : root.muted
                    text: root.current.activeFocus ? "Keyboard focus" : "Click terminal to focus"
                }
            }
            Rectangle { y: 42; width: parent.width; height: 1; color: root.line }
            Surface { id: shell; session: 0 }
            Surface { id: codex; session: 1 }
        }
    }
}

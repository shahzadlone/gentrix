pragma ComponentBehavior: Bound
import QtQuick

Item {
    id: matrix
    clip: true
    property int tick: 0
    readonly property string alphabet: "01+-=*;:ABCDEF3456789/"
    readonly property list<string> shades: ["#0c1c14", "#0e261a", "#103522", "#14472c",
                                             "#145635", "#186940", "#238c53", "#59c889"]
    Timer {
        interval: 83
        running: matrix.visible
        repeat: true
        onTriggered: ++matrix.tick
    }

    // Move a retained column of text as a unit. Reshape only once per pass,
    // while the entire column is out of view.
    Repeater {
        model: 16
        Text {
            id: stream
            required property int index
            readonly property int distance: matrix.height + 136
            readonly property int offset: index * 173 + matrix.tick * (3 + index % 5)
            readonly property int pass: Math.floor(offset / distance)
            x: 3 + index * 13
            y: offset % distance - 136
            font.family: "monospace"
            font.pixelSize: 12
            lineHeightMode: Text.FixedHeight
            lineHeight: 16
            textFormat: Text.StyledText
            Accessible.ignored: true
            text: {
                let column = ""
                for (let i = 0; i < matrix.shades.length; ++i) {
                    const glyph = (pass * 19 + index * 7 + i * (13 + index + i)) % matrix.alphabet.length
                    if (i) column += "<br>"
                    column += "<font color='" + matrix.shades[i] + "'>" + matrix.alphabet[glyph] + "</font>"
                }
                return column
            }
        }
    }
}

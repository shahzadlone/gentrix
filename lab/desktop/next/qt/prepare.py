"""Build a separate Qt desktop. Never patch the integrated client in place."""

import argparse
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("out", type=Path)
parser.add_argument("--original-gate", action="store_true", help="Control: require a changed texture key")
parser.add_argument("--tab-focus", action="store_true", help="Keep session buttons in tab order without taking pointer focus")
args = parser.parse_args()
qt = args.out.resolve()
shutil.copytree(LAB / "integrated/qt", qt)
shutil.copy(LAB.parents[1] / "design/marks/weave.png", qt)
shutil.copy(HERE / "projection.h", qt)


def replace(name, before, after):
    target = qt / name
    text = target.read_text()
    if text.count(before) != 1:
        raise ValueError(f"Update variant for {name}: {before!r}")
    target.write_text(text.replace(before, after))


replace(
    "trial.pro",
    "brand.files = ../../../../design/marks/weave.png\nbrand.base = ../../../../design/marks",
    "brand.files = weave.png\nQT += quick-private",
)
replace(
    "main.cpp",
    "    TerminalInput() {",
    """    QString contents;
    int caret = 0;
    Q_INVOKABLE void project(const QString &grid, int row, int column);
    TerminalInput() {""",
)
replace(
    "main.cpp",
    "// A WebEngine resize notification describes layout, not the frame Qt will draw.",
    '#include "projection.h"\n\n// A WebEngine resize notification describes layout, not the frame Qt will draw.',
)
if not args.original_gate:
    # QSGSoftwarePixmapTexture::comparisonKey() always returns zero. In raster
    # mode require both a changed backing size and an exact viewport match.
    # Keep the original key check on GPU paths, whose backing can be padded.
    replace(
        "main.cpp",
        "    qint64 previous = 0;",
        "    qint64 previous = 0;\n    QSize previousSize;",
    )
    replace(
        "main.cpp",
        "        if (!request) {\n            previous = key;",
        """        const auto backing = texture->textureSize();
        if (!request) {
            previousSize = backing;
            previous = key;""",
    )
    replace(
        "main.cpp",
        """        if (laidOut && key != previous && source.size().toSize() == size
            && QRectF(QPointF(), texture->textureSize()).contains(source)) {
            previous = key;""",
        """        const bool swapped = raster ? backing != previousSize && backing == size : key != previous;
        if (laidOut && swapped && source.size().toSize() == size
            && QRectF(QPointF(), backing).contains(source)) {
            previousSize = backing;
            previous = key;""",
    )
    replace(
        "main.cpp",
        "    QSize size;\n    bool laidOut = false;",
        "    QSize size;\n    bool raster = false;\n    bool laidOut = false;",
    )
    replace(
        "main.cpp",
        "            probe = new FrameProbe;",
        """            probe = new FrameProbe;
            probe->raster = window()->rendererInterface()->graphicsApi() == QSGRendererInterface::Software;""",
    )
replace(
    "main.cpp",
    "    QQmlApplicationEngine engine;",
    """    QQmlApplicationEngine engine;
    QAccessible::installFactory([](const QString &key, QObject *object) -> QAccessibleInterface * {
        if (key == "TerminalInput")
            return new TerminalView(static_cast<TerminalInput *>(object));
        return nullptr;
    });""",
)
replace(
    "Main.qml",
    "            pane.snapshot = text",
    "            pane.snapshot = text\n            pane.project(text, row, column)",
)
replace(
    "Main.qml",
    "        Accessible.description: snapshot",
    "        readonly property real advance: metrics.advanceWidth",
)
replace(
    "Main.qml",
    "            Accessible.role: Accessible.StaticText\n            Accessible.name: text",
    "            Accessible.ignored: true",
)
if args.tab_focus:
    replace(
        "Main.qml",
        "        property bool inSidebar: false",
        "        property bool inSidebar: false\n        focusPolicy: Qt.TabFocus",
    )
subprocess.run(["qmake6", "trial.pro"], cwd=qt, check=True)
subprocess.run(["make", "-j2"], cwd=qt, check=True)

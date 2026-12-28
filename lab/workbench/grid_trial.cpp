// Run under a private Xvfb with a disposable TMPDIR. Arguments: keeper workbench.
#include "grid.hpp"
#include <QJsonDocument>
#include <QLocalSocket>
#include <QProcess>
#include <QScopeGuard>
#include <QScreen>
#include <QTemporaryDir>
#include <QTest>
#include <cstdio>
#include <stdexcept>

static void require(bool ok, const char *message) {
    if (!ok) throw std::runtime_error(message);
}

int main(int argc, char **argv) try {
    QApplication app(argc, argv);
    require(argc == 3, "usage: grid_trial KEEPER WORKBENCH");
    QTemporaryDir runtime;
    require(runtime.isValid(), "private runtime");
    const QString root = runtime.path();
    QProcess keeper, host;
    auto cleanup = qScopeGuard([&] {
        for (auto *proc : {&host, &keeper}) {
            proc->terminate();
            proc->waitForFinished(3000);
        }
    });
    auto start = [](QProcess &p, QString program, QStringList args) {
        p.setProcessChannelMode(QProcess::ForwardedErrorChannel);
        p.start(program, args);
        require(p.waitForReadyRead(5000), "ready line");
        auto parts = p.readLine().trimmed().split(' ');
        require(parts.value(0) == "ready", "service startup");
        return QString::fromUtf8(parts.value(1));
    };
    const auto owner = start(keeper, argv[1], {"-d", root, "single"});
    require(start(host, argv[2], {root, "serve", owner, argv[1], "--bare"}) == owner, "owner");
    QLocalSocket conn;
    conn.connectToServer(root + "/workspace");
    require(conn.waitForConnected(1000), "workspace connection");
    QJsonObject state;
    auto call = [&](QString op, QString text = {}) {
        QJsonObject request{{"op", op}, {"revision", state["revision"]}, {"grant", state["grant"]}, {"text", text}};
        conn.write(QJsonDocument(request).toJson(QJsonDocument::Compact) + '\n');
        while (!conn.canReadLine()) require(conn.waitForReadyRead(3000), "workspace response");
        auto response = QJsonDocument::fromJson(conn.readLine()).object();
        require(response.contains("state"), qPrintable(response["error"].toString()));
        state = response["state"].toObject();
        return state["panes"].toArray().at(0).toObject();
    };
    auto until = [&](auto ready) {
        QJsonObject pane;
        require(QTest::qWaitFor([&] { pane = call("state"); return ready(pane); }, 3000), "VT update");
        return pane;
    };
    until([](QJsonObject p) { return p["text"].toString().startsWith("lab $"); });
    call("take");
    // The same interactive Bash pauses between redraws. Suppress input echo so
    // changing just the badge background is genuinely a style-only write.
    call("send", R"(stty -echo; printf '\033[2J\033[H\033[38;5;196mHEAD\033[0m\033[36;118Hab界Z)"
                 R"(\033[38;1HCafé 𝕏 界 \033[1;4;48;2;255;193;99mPASS\033[0m\033[40;1Hlab $ '; read -r; )"
                 R"(printf '\033[38;11H\033[1;4;48;2;103;231;179mPASS\033[0m\033[40;7H'; read -r; )"
                 R"(printf '\033[?1049h\033[2J\033[Hother'; read -r; printf '\033[?1049l'; read -r; stty echo)");
    auto first = until([](QJsonObject p) { return p["text"].toString().startsWith("HEAD\n"); });
    QProcess capture;
    capture.start(argv[1], {"-d", root, "capture", "0", owner});
    require(capture.waitForFinished(2000) && capture.readAll() == first["text"].toString().toUtf8(), "plain capture");
    ShellGrid w;
    w.resize(640, 90);
    w.display(first);
    w.show();
    require(QTest::qWaitForWindowExposed(&w, 2000), "grid exposure");
    auto *iface = QAccessible::queryAccessibleInterface(&w);
    require(iface && iface->state().readOnly && iface->state().selectableText, "read-only selectable output");
    auto *api = iface->textInterface();
    require(api, "accessible text");
    const QString plain = api->text(0, -1);
    int accent = plain.indexOf("é"), math = plain.indexOf("𝕏"), wide = plain.lastIndexOf("界");
    int badge = plain.indexOf("PASS"), prompt = plain.lastIndexOf("lab $");
    require(accent > 0 && math > 0 && wide > math && badge > wide && prompt > badge &&
            plain.contains("ab界Z") && plain == iface->text(QAccessible::Value), "clusters and soft-wrap join");
    auto point = [&](int offset) { return w.viewport()->mapFromGlobal(api->characterRect(offset).center()); };
    require(w.viewport()->rect().contains(point(prompt)) && !w.viewport()->rect().contains(point(0)), "short prompt");
    require(api->characterRect(accent) == api->characterRect(accent + 1) &&
            api->characterRect(math) == api->characterRect(math + 1), "UTF-16 geometry");
    const auto tail = api->characterRect(wide).topRight() + QPoint(-2, 3);
    require(api->characterRect(wide).width() == api->characterRect(accent).width() * 2 &&
            api->offsetAtPoint(tail) == wide, "wide tail hit");
    auto copied = [&](QString expected) {
        QTest::keyClick(&w, Qt::Key_C, Qt::ControlModifier);
        require(QApplication::clipboard()->text() == expected, "cluster-safe copy");
    };
    api->addSelection(math + 1, math + 2);
    copied("𝕏");
    api->setSelection(0, accent + 1, accent + 2);
    copied("é");
    QTest::mousePress(w.viewport(), Qt::LeftButton, {}, w.viewport()->mapFromGlobal(tail));
    QTest::mouseRelease(w.viewport(), Qt::LeftButton, {}, point(accent));
    copied("é 𝕏 界");
    auto check = [&](QString color) {
        int a, b;
        const auto style = api->attributes(badge, &a, &b);
        QApplication::processEvents();
        QApplication::sync();
        const auto pixel = api->characterRect(badge).topLeft();
        const auto image = w.screen()->grabWindow(0, pixel.x(), pixel.y(), 1, 1).toImage();
        require(a == badge && b == badge + 1 && style.contains("background-color:" + color + ";") &&
                style.contains("font-weight:bold;") && style.contains("text-underline-style:solid;") &&
                image.pixelColor(0, 0).name() == color, "accessible and painted style");
    };
    check("#ffc163");
    call("send");
    auto recolored = until([&](QJsonObject p) { return p["grid"] != first["grid"]; });
    w.display(recolored);
    require(api->text(0, -1) == plain && api->selectionCount(), "style-only write preserves selection");
    check("#67e7b3");
    copied("é 𝕏 界");
    api->scrollToSubstring(0, 4);
    int a, b;
    require(w.viewport()->rect().contains(point(0)) && api->attributes(0, &a, &b).contains("color:#ff0000;"),
            "palette and accessible scrolling");
    w.resize(640, 900);
    QApplication::processEvents();
    require(w.viewport()->rect().contains(point(0)) && w.viewport()->rect().contains(point(prompt)), "tall prompt");
    call("send");
    w.display(until([](QJsonObject p) { return p["grid"].toObject()["alternate"].toBool(); }));
    require(api->text(0, -1) == "other" && !api->selectionCount(), "alternate isolation");
    call("send");
    w.display(until([](QJsonObject p) { return !p["grid"].toObject()["alternate"].toBool(); }));
    require(api->text(0, -1) == plain, "primary restore");
    api->addSelection(accent, badge);
    w.display(call("park"));
    require(!api->characterCount() && !api->selectionCount(), "park clears output");
    std::puts("Live grid: plain capture, wraps, UTF-16, copy, paint, scroll, alternate and park passed");
    return 0;
} catch (const std::exception &e) {
    std::fprintf(stderr, "grid_trial: %s\n", e.what());
    return 1;
}

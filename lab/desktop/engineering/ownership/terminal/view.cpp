// A read-only view of actual keeper output, not a terminal renderer.
#include <QAccessible>
#include <QApplication>
#include <QClipboard>
#include <QFile>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QPlainTextEdit>
#include <QSocketNotifier>
#include <QTest>
#include <QVBoxLayout>
#include <cstdio>
#include <unistd.h>

int main(int argc, char **argv) {
    QApplication app(argc, argv);
    if (argc == 2 && QByteArray(argv[1]) == "--read") {
        const auto data = app.clipboard()->text().toUtf8();
        return fwrite(data.data(), 1, data.size(), stdout) == size_t(data.size()) ? 0 : 1;
    }
    if (argc != 8) return 2;
    QFile file(argv[1]);
    if (!file.open(QIODevice::ReadOnly)) return 3;
    const auto raw = file.readAll();
    const auto text = QString::fromUtf8(raw);
    const int left = atoi(argv[2]), right = atoi(argv[3]);
    QWidget window;
    window.setWindowTitle("Gentrix history study");
    window.setStyleSheet(R"(
        QWidget { font: 16px 'Noto Sans'; color: #c6d6d9; background: #13202a; }
        QLabel#title { color: #e7f5f1; font-size: 25px; font-weight: 600; }
        QLabel#notice { color: #ffce85; border-left: 3px solid #e9ab59; padding-left: 12px; }
        QLabel#info { color: #7ad8c1; font-size: 15px; }
        QPlainTextEdit { font: 17px 'Noto Sans Mono'; color: #d8e6ed; background: #0c151c;
            border: 1px solid #35515f; border-radius: 6px; padding: 9px;
            selection-color: #ecfffe; selection-background-color: #126766; }
    )");
    auto *layout = new QVBoxLayout(&window);
    layout->setContentsMargins(25, 20, 25, 20);
    layout->setSpacing(14);
    auto label = [&](const char *name, const QString &value) {
        auto *line = new QLabel(value);
        line->setObjectName(name);
        layout->addWidget(line);
    };
    label("title", QString::fromUtf8(argv[4]));
    if (*argv[5]) label("notice", QString::fromUtf8(argv[5]));
    auto *view = new QPlainTextEdit;
    view->setReadOnly(true);
    view->setAccessibleName(QString::fromUtf8(argv[6]));
    view->setPlainText(text);
    layout->addWidget(view);
    label("info", QString("%1 bytes    /    %2 lines    /    UTF-16 selection   [%3, %4)")
        .arg(raw.size()).arg(view->blockCount()).arg(left).arg(right));
    window.resize(1030, view->blockCount() > 8 ? 380 : 260);
    window.show();
    window.activateWindow();
    view->setFocus();
    if (!QTest::qWaitForWindowExposed(&window)) return 4;
    auto cursor = view->textCursor();
    cursor.setPosition(left);
    cursor.setPosition(right, QTextCursor::KeepAnchor);
    view->setTextCursor(cursor);
    QTest::keyClick(view, Qt::Key_C, Qt::ControlModifier);
    app.processEvents();
    auto *iface = QAccessible::queryAccessibleInterface(view);
    auto *access = iface ? iface->textInterface() : nullptr;
    if (!access || access->selectionCount() != 1 || !app.clipboard()->ownsClipboard()) return 5;
    int start, end;
    access->selection(0, &start, &end);
    const QJsonObject result{{"start", start}, {"end", end}, {"count", access->characterCount()},
        {"range", access->text(start, end)}, {"qt", qVersion()}, {"readonly", iface->state().readOnly != 0}};
    if (*argv[7] && !window.grab().save(argv[7], "WEBP", 100)) return 6;
    QSocketNotifier done(STDIN_FILENO, QSocketNotifier::Read);
    QObject::connect(&done, &QSocketNotifier::activated, &app, &QApplication::quit);
    puts(QJsonDocument(result).toJson(QJsonDocument::Compact));
    fflush(stdout);
    return app.exec();
}

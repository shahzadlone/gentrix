#include <QGuiApplication>
#include <QInputMethod>
#include <QKeyEvent>
#include <QQmlApplicationEngine>
#include <QQuickItem>
#include <QSocketNotifier>
#include <QtWebEngineQuick/qtwebenginequickglobal.h>
#include <cerrno>
#include <cstdio>
#include <unistd.h>

class Console : public QSocketNotifier {
    Q_OBJECT
    QByteArray pending;

    void receive() {
        char bytes[8192];
        const auto n = read(STDIN_FILENO, bytes, sizeof bytes);
        if (n < 0 && (errno == EINTR || errno == EAGAIN))
            return;
        if (n <= 0) {
            if (n < 0)
                perror("stdin");
            setEnabled(false);
            QCoreApplication::exit(n < 0 ? 1 : 0);
            return;
        }
        pending.append(bytes, n);
        QByteArrayView rest(pending);
        for (;;) {
            const auto end = rest.indexOf('\n');
            if (end < 0)
                break;
            const auto line = rest.first(end);
            if (line == "quit") {
                QCoreApplication::quit();
                return;
            }
            if (line.startsWith("grid ")) {
                auto frame = line.sliced(5);
                int fields[3];
                for (auto &field : fields) {
                    const auto space = frame.indexOf(' ');
                    if (space < 0) {
                        QCoreApplication::exit(1);
                        return;
                    }
                    field = frame.first(space).toInt();
                    frame = frame.sliced(space + 1);
                }
                const auto hex = QByteArray::fromRawData(frame.data(), frame.size());
                emit grid(fields[0], fields[1], fields[2], QString::fromUtf8(QByteArray::fromHex(hex)));
            }
            rest = rest.sliced(end + 1);
        }
        pending.remove(0, pending.size() - rest.size());
    }

public:
    Console() : QSocketNotifier(STDIN_FILENO, Read) {
        connect(this, &QSocketNotifier::activated, this, &Console::receive);
    }

    Q_INVOKABLE void report(const QString &event) {
        puts(event.toUtf8().constData());
        fflush(stdout);
    }

signals:
    void grid(int session, int column, int row, const QString &text);
};

// Each terminal has its own focus target. Never capture keys at the window level:
// a WebEngine editor must receive normal shortcut and input-method dispatch.
class TerminalInput : public QQuickItem {
    Q_OBJECT
    Q_PROPERTY(int session MEMBER session NOTIFY sessionChanged REQUIRED)
    Q_PROPERTY(QRectF cursorArea MEMBER cursorArea NOTIFY cursorAreaChanged)
    Q_PROPERTY(QString composition READ preedit NOTIFY compositionChanged)
    int session = 0;
    QRectF cursorArea;
    QString composition;

    void send(const QByteArray &bytes) const {
        printf("key %d %s\n", session, bytes.toHex().constData());
        fflush(stdout);
    }

    void keyPressEvent(QKeyEvent *event) override {
        const int key = event->key();
        const auto mods = event->modifiers();
        QByteArray bytes;
        switch (key) {
        case Qt::Key_Return: case Qt::Key_Enter: bytes = "\r"; break;
        case Qt::Key_Escape: bytes = "\033"; break;
        case Qt::Key_Backspace: bytes = "\177"; break;
        case Qt::Key_Tab: bytes = "\t"; break;
        case Qt::Key_Backtab: bytes = "\033[Z"; break;
        case Qt::Key_Up: bytes = "\033[A"; break;
        case Qt::Key_Down: bytes = "\033[B"; break;
        case Qt::Key_Right: bytes = "\033[C"; break;
        case Qt::Key_Left: bytes = "\033[D"; break;
        case Qt::Key_Home: bytes = "\033[H"; break;
        case Qt::Key_End: bytes = "\033[F"; break;
        case Qt::Key_Insert: bytes = "\033[2~"; break;
        case Qt::Key_Delete: bytes = "\033[3~"; break;
        case Qt::Key_PageUp: bytes = "\033[5~"; break;
        case Qt::Key_PageDown: bytes = "\033[6~"; break;
        default:
            if ((mods & Qt::ControlModifier) && (key == Qt::Key_Space || (key >= '@' && key <= '_')))
                bytes.append(char(key & 31));
            else
                bytes = event->text().toUtf8();
            if (bytes.isEmpty()) {
                event->ignore();
                return;
            }
        }
        if (mods & Qt::AltModifier)
            bytes.prepend('\033');
        send(bytes);
    }

    void inputMethodEvent(QInputMethodEvent *event) override {
        if (!event->commitString().isEmpty())
            send(event->commitString().toUtf8());
        composition = event->preeditString();
        emit compositionChanged();
        event->accept();
    }

    QVariant inputMethodQuery(Qt::InputMethodQuery query) const override {
        if (query == Qt::ImCursorRectangle)
            return cursorArea;
        return QQuickItem::inputMethodQuery(query);
    }

    void focusOutEvent(QFocusEvent *event) override {
        if (!composition.isEmpty()) {
            QGuiApplication::inputMethod()->reset();
            composition.clear();
            emit compositionChanged();
        }
        QQuickItem::focusOutEvent(event);
    }

public:
    TerminalInput() {
        setFlag(ItemAcceptsInputMethod);
        setActiveFocusOnTab(true);
        connect(this, &TerminalInput::cursorAreaChanged, this, [this] {
            if (hasActiveFocus())
                QGuiApplication::inputMethod()->update(Qt::ImCursorRectangle);
        });
    }
    const QString &preedit() const { return composition; }

signals:
    void sessionChanged();
    void cursorAreaChanged();
    void compositionChanged();
};

int main(int argc, char **argv) {
    const QString directory = qEnvironmentVariable("TRIAL_DIR");
    const QString origin = qEnvironmentVariable("TRIAL_URL");
    if (directory.isEmpty() || origin.isEmpty()) {
        fputs("Set TRIAL_DIR and TRIAL_URL\n", stderr);
        return 1;
    }
    QtWebEngineQuick::initialize();
    QGuiApplication app(argc, argv);
    qmlRegisterType<TerminalInput>("Gentrix", 1, 0, "TerminalInput");
    Console pipe;
    QQmlApplicationEngine engine;
    engine.setInitialProperties({{"host", QVariant::fromValue(&pipe)},
                                 {"directory", directory}, {"origin", origin}});
    engine.load(QUrl("qrc:/Main.qml"));
    return engine.rootObjects().isEmpty() ? 1 : app.exec();
}

#include "main.moc"

#include <QGuiApplication>
#if QT_CONFIG(xcb)
#include <QAbstractNativeEventFilter>
#include <xcb/xcb.h>
#endif
#include <QInputMethod>
#include <QKeyEvent>
#include <QQmlApplicationEngine>
#include <QQuickItem>
#include <QQuickWindow>
#include <QSGImageNode>
#include <QSocketNotifier>
#include <QtWebEngineQuick/qtwebenginequickglobal.h>
#include <cerrno>
#include <cstdio>
#include <memory>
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

// A WebEngine resize notification describes layout, not the frame Qt will draw.
// Inspect only this view's scene graph on the render thread. Don't own, retain,
// or change any Chromium texture or node.
class FrameProbe : public QObject, public QSGNode {
    Q_OBJECT
    qint64 previous = 0;

    static QSGImageNode *findImage(QSGNode *node) {
        if (auto image = dynamic_cast<QSGImageNode *>(node))
            return image;
        for (auto child = node->firstChild(); child; child = child->nextSibling())
            if (auto image = findImage(child))
                return image;
        return nullptr;
    }

    void preprocess() override {
        auto image = findImage(QSGNode::parent());
        if (!image || !image->texture())
            return;
        const auto texture = image->texture();
        const auto key = texture->comparisonKey();
        if (!request) {
            previous = key;
            return;
        }
        // GPU backing allocations can be wider than the viewport. The old
        // frame may already have the new source rect, so also require a swap.
        const auto source = image->sourceRect();
        if (laidOut && key != previous && source.size().toSize() == size
            && QRectF(QPointF(), texture->textureSize()).contains(source)) {
            previous = key;
            emit ready(request);
            request = 0;
        }
    }

public:
    QSize size;
    bool laidOut = false;
    int request = 0;
    FrameProbe() { setFlag(UsePreprocess); }

signals:
    void ready(int request);
};

class WebFrame : public QQuickItem {
    Q_OBJECT
    Q_PROPERTY(int request MEMBER serial NOTIFY requestChanged)
    Q_PROPERTY(bool laidOut MEMBER laidOut NOTIFY laidOutChanged)
    int serial = -1;
    bool laidOut = false;

    QSGNode *updatePaintNode(QSGNode *node, UpdatePaintNodeData *) override {
        if (serial < 0) {
            delete node;
            return nullptr;
        }
        auto probe = static_cast<FrameProbe *>(node);
        if (!probe) {
            probe = new FrameProbe;
            connect(probe, &FrameProbe::ready, this, &WebFrame::ready, Qt::QueuedConnection);
        }
        probe->size = (size() * window()->effectiveDevicePixelRatio()).toSize();
        probe->request = serial;
        probe->laidOut = laidOut;
        return probe;
    }

public:
    WebFrame() {
        setFlag(ItemHasContents);
        connect(this, &WebFrame::requestChanged, this, &WebFrame::update);
        connect(this, &WebFrame::laidOutChanged, this, &WebFrame::update);
    }

signals:
    void requestChanged();
    void laidOutChanged();
    void ready(int request);
};

// A press immediately after dropping the splitter can otherwise be hit-tested
// by Chromium against the previous viewport. Delay only that click, and let Qt
// route the original window coordinates once both views are ready.
class PendingClick : public QQuickItem
#if QT_CONFIG(xcb)
                   , public QAbstractNativeEventFilter
#endif
{
    Q_OBJECT
    std::unique_ptr<QMouseEvent> press, release;

#if QT_CONFIG(xcb)
    // On X11 Qt may defer the active-window change past the swap. Observe
    // the native focus loss only while holding a click. Never consume it.
    bool nativeEventFilter(const QByteArray &type, void *message, qintptr *) override {
        if (type == "xcb_generic_event_t") {
            auto event = static_cast<xcb_generic_event_t *>(message);
            if ((event->response_type & 0x7f) == XCB_FOCUS_OUT
                && static_cast<xcb_focus_out_event_t *>(message)->event == window()->winId())
                discard();
        }
        return false;
    }
#endif

    void discard() {
#if QT_CONFIG(xcb)
        if (press)
            qApp->removeNativeEventFilter(this);
#endif
        press.reset();
        release.reset();
    }

    static std::unique_ptr<QMouseEvent> copy(QMouseEvent *event) {
        auto saved = std::make_unique<QMouseEvent>(
            event->type(), event->scenePosition(), event->globalPosition(), event->button(),
            event->buttons(), event->modifiers(), event->pointingDevice());
        saved->setTimestamp(event->timestamp());
        return saved;
    }

    void mousePressEvent(QMouseEvent *event) override {
        if (press) {
            discard();
            return;
        }
        press = copy(event);
#if QT_CONFIG(xcb)
        qApp->installNativeEventFilter(this);
#endif
    }
    void mouseReleaseEvent(QMouseEvent *event) override {
        if (press)
            release = copy(event);
    }

public:
    PendingClick() {
        setAcceptedMouseButtons(Qt::LeftButton);
        connect(this, &QQuickItem::visibleChanged, this, &PendingClick::discard);
    }

    Q_INVOKABLE void deliver() {
        if (!press || !isVisible() || !window()->isActive())
            return;
        // This is called only for a successful handoff of the same layout.
        // Hide before dispatch so Qt hit-tests the browser, not the guard.
#if QT_CONFIG(xcb)
        qApp->removeNativeEventFilter(this);
#endif
        const auto down = std::move(press);
        const auto up = std::move(release);
        setVisible(false);
        QCoreApplication::sendEvent(window(), down.get());
        if (up)
            QCoreApplication::sendEvent(window(), up.get());
    }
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
    qmlRegisterType<WebFrame>("Gentrix", 1, 0, "WebFrame");
    qmlRegisterType<PendingClick>("Gentrix", 1, 0, "PendingClick");
    Console pipe;
    QQmlApplicationEngine engine;
    engine.setInitialProperties({{"host", QVariant::fromValue(&pipe)},
                                 {"directResize", qEnvironmentVariable("TRIAL_QT_RESIZE") == "direct"},
                                 {"directory", directory}, {"origin", origin}});
    engine.load(QUrl("qrc:/Main.qml"));
    return engine.rootObjects().isEmpty() ? 1 : app.exec();
}

#include "main.moc"

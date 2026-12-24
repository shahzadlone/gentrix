// A private, lock-step test transport; no PTY, WebEngine or real account.
#include <QGuiApplication>
#include <QQmlContext>
#include <QQmlEngine>
#include <QQuickImageProvider>
#include <QQuickView>
#include <QSocketNotifier>
#include <QKeyEvent>
#include <iostream>

// Only the provider's fixed RGBA buffer is addressable. Never resolve an input URL.
class Thumbnail final : public QQuickImageProvider {
    QImage image;
    unsigned version = 0;
public:
    Thumbnail() : QQuickImageProvider(Image) {}
    QString update(const QString &hex) {
        image = {};
        if (hex.size() != 320 * 400 * 8) return {};
        QByteArray bytes = QByteArray::fromHex(hex.toLatin1());
        if (bytes.size() != 320 * 400 * 4) return {};
        image = QImage(reinterpret_cast<const uchar *>(bytes.constData()),
                       320, 400, QImage::Format_RGBA8888).copy();
        return QStringLiteral("image://thumbnail/") + QString::number(++version);
    }
    QImage requestImage(const QString &, QSize *size, const QSize &) override {
        *size = image.size();
        return image;
    }
};

class View final : public QQuickView {
    void keyPressEvent(QKeyEvent *event) override {
        const auto key = event->key();
        switch (key) {
        case Qt::Key_V: std::cout << "v"; break;
        case Qt::Key_A: std::cout << "a"; break;
        case Qt::Key_S: std::cout << "s"; break;
        case Qt::Key_C: std::cout << "c"; break;
        case Qt::Key_PageUp: std::cout << "pageup"; break;
        case Qt::Key_PageDown: std::cout << "pagedown"; break;
        case Qt::Key_Up: std::cout << "up"; break;
        case Qt::Key_Down: std::cout << "down"; break;
        case Qt::Key_Home: std::cout << "home"; break;
        case Qt::Key_End: std::cout << "end"; break;
        case Qt::Key_Return: std::cout << "enter"; break;
        default: return;
        }
        std::cout << std::endl;
    }
};

int main(int argc, char **argv) {
    QGuiApplication app(argc, argv);
    View view;
    auto *thumbnail = new Thumbnail;
    view.engine()->addImageProvider("thumbnail", thumbnail);
    view.setFlags(Qt::Window | Qt::FramelessWindowHint);
    view.rootContext()->setContextProperty("page", QStringList{});
    view.setSource(QUrl::fromLocalFile(argv[1]));
    if (view.status() != QQuickView::Ready) return 1;
    QSocketNotifier input(0, QSocketNotifier::Read);
    QObject::connect(&input, &QSocketNotifier::activated, [&] {
        std::string line;
        if (!std::getline(std::cin, line)) return app.quit();
        auto page = QString::fromStdString(line).split('\t');
        auto source = thumbnail->update(page.value(17));
        if (page.size() > 17) page[17] = source;
        view.rootContext()->setContextProperty("page", page);
    });
    view.show();
    return app.exec();
}

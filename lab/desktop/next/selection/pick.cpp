// A private, lock-step test transport; no PTY, WebEngine or real account.
#include <QGuiApplication>
#include <QQmlContext>
#include <QQuickView>
#include <QSocketNotifier>
#include <QKeyEvent>
#include <iostream>

class View final : public QQuickView {
    void keyPressEvent(QKeyEvent *event) override {
        const auto key = event->key();
        switch (key) {
        case Qt::Key_V: std::cout << "v"; break;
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
    view.setFlags(Qt::Window | Qt::FramelessWindowHint);
    view.rootContext()->setContextProperty("page", QStringList{});
    view.setSource(QUrl::fromLocalFile(argv[1]));
    if (view.status() != QQuickView::Ready) return 1;
    QSocketNotifier input(0, QSocketNotifier::Read);
    QObject::connect(&input, &QSocketNotifier::activated, [&] {
        std::string line;
        if (!std::getline(std::cin, line)) return app.quit();
        view.rootContext()->setContextProperty("page", QString::fromStdString(line).split('\t'));
    });
    view.show();
    return app.exec();
}

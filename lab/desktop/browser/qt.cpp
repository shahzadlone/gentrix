#include <QApplication>
#include <QHBoxLayout>
#include <QJsonArray>
#include <QJsonDocument>
#include <QSocketNotifier>
#include <QWebEngineDownloadRequest>
#include <QWebEngineProfile>
#include <QWebEngineScript>
#include <QWebEngineView>
#include <QtWebEngineCore/qtwebenginecoreglobal.h>
#include <iostream>

static void send(QJsonArray event) {
    std::cout << QJsonDocument(event).toJson(QJsonDocument::Compact).constData() << std::endl;
}

int main(int argc, char **argv) {
    QApplication app(argc, argv);
    const QString root = argv[1];
    const QUrl url(argv[2]);
    QWebEngineProfile left("left"), right("right");
    QWidget win(nullptr, Qt::FramelessWindowHint);
    QHBoxLayout layout(&win);
    layout.setSpacing(0);
    layout.setContentsMargins(0, 0, 0, 0);
    QWebEngineView tools;
    tools.setWindowFlags(Qt::FramelessWindowHint);
    tools.setGeometry(0, 0, 1100, 680);
    QWebEnginePage *pages[2];
    for (int i = 0; i < 2; ++i) {
        auto profile = i ? &right : &left;
        profile->setPersistentStoragePath(root + "/profile" + QString::number(i));
        auto view = new QWebEngineView(profile, &win);
        layout.addWidget(view, 1);
        pages[i] = view->page();
        QObject::connect(profile, &QWebEngineProfile::downloadRequested, [i, root](QWebEngineDownloadRequest *item) {
            item->setDownloadDirectory(root);
            item->setDownloadFileName(QString::number(i) + ".bin");
            QObject::connect(item, &QWebEngineDownloadRequest::isFinishedChanged, [i, item] {
                send({"file", i, item->state() == QWebEngineDownloadRequest::DownloadCompleted ? "completed" : "failed"});
            });
            item->accept();
        });
        QObject::connect(view, &QWebEngineView::loadFinished, [i](bool ok) {
            if (ok) send({"load", i});
        });
        QObject::connect(pages[i], &QWebEnginePage::renderProcessTerminated,
                         [i](QWebEnginePage::RenderProcessTerminationStatus status, int code) {
            send({"lost", i, status == QWebEnginePage::KilledTerminationStatus ? "killed" : "terminated", code});
        });
        view->load(url);
    }
    win.setGeometry(0, 0, 1100, 680);
    win.show();
    send({"version", QString("Qt %1, WebEngine %2, Chromium %3").arg(qVersion(), qWebEngineVersion(), qWebEngineChromiumVersion())});
    QSocketNotifier input(0, QSocketNotifier::Read);
    QObject::connect(&input, &QSocketNotifier::activated, [&] {
        std::string line;
        if (!std::getline(std::cin, line)) return app.quit();
        const auto message = QJsonDocument::fromJson(QByteArray::fromStdString(line)).array();
        const auto cmd = message[0].toString();
        const int i = message[1].toInt();
        auto page = pages[i];
        if (cmd == "eval") {
            page->runJavaScript(message[2].toString(), QWebEngineScript::ApplicationWorld,
                                [i](const QVariant &value) { send({"value", i, value.toString()}); });
        } else if (cmd == "reload") {
            page->triggerAction(QWebEnginePage::Reload);
        } else if (cmd == "renderer") {
            send({"renderer", i, page->renderProcessPid()});
        } else if (cmd == "inspect") {
            page->setDevToolsPage(tools.page());
            tools.show();
            tools.raise();
            tools.activateWindow();
        } else if (cmd == "quit") {
            app.quit();
        }
    });
    return app.exec();
}

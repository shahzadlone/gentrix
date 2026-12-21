#include <QGuiApplication>
#include <QQmlApplicationEngine>
#include <QSocketNotifier>
#include <cerrno>
#include <cstdio>
#include <unistd.h>

class Console : public QSocketNotifier {
    Q_OBJECT
    QByteArray pending;

public:
    Console() : QSocketNotifier(STDIN_FILENO, Read) {
        connect(this, &QSocketNotifier::activated, this, [this] {
            char bytes[4096];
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
            qsizetype start = 0;
            for (;;) {
                const auto end = pending.indexOf('\n', start);
                if (end < 0)
                    break;
                emit command(QString::fromUtf8(pending.constData() + start, end - start));
                start = end + 1;
            }
            pending.remove(0, start);
        });
    }

    Q_INVOKABLE void report(const QString &event) {
        puts(event.toUtf8().constData());
        fflush(stdout);
    }

signals:
    void command(const QString &line);
};

int main(int argc, char **argv) {
    const QString dir = qEnvironmentVariable("TRIAL_DIR");
    const QString url = qEnvironmentVariable("TRIAL_URL");
    if (dir.isEmpty() || url.isEmpty()) {
        fputs("Set TRIAL_DIR and TRIAL_URL\n", stderr);
        return 1;
    }
    QGuiApplication app(argc, argv);
    Console pipe;
    QQmlApplicationEngine engine;
    engine.setInitialProperties({{"host", QVariant::fromValue(&pipe)},
                                 {"directory", dir}, {"origin", url}});
    engine.load(QUrl("qrc:/Main.qml"));
    return engine.rootObjects().isEmpty() ? 1 : app.exec();
}

#include "main.moc"

// One outstanding tab/split per space in the private Linux study profile.
// Never persist shell input or a model decision. A restart can only inspect.
#include <fcntl.h>
#include <sys/file.h>
#include <unistd.h>
#include <csignal>

class PendingLayout {
    const QString space;
    const QString file;
    QFile lock;
    QJsonObject request;
    bool writable = false;

    bool syncDirectory() const {
        const auto path = QFile::encodeName(QFileInfo(file).absolutePath());
        const int dir = ::open(path.constData(), O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        if (dir < 0) return false;
        const bool synced = ::fsync(dir) == 0;
        ::close(dir);
        return synced;
    }

public:
    PendingLayout(const QString &socket, const QString &key)
        : space(key), file(socket + "." + key + ".pending"), lock(file + ".lock") {
        if (!lock.open(QIODevice::ReadWrite) || ::flock(lock.handle(), LOCK_EX | LOCK_NB) != 0) return;
        QFile saved(file);
        if (saved.exists()) {
            if (!saved.open(QIODevice::ReadOnly) || saved.size() > 512) return;
            const auto item = QJsonDocument::fromJson(saved.readAll()).object();
            const auto id = item["allocation"].toString();
            const bool tab = item["op"] == "new" && item.size() == 4;
            const bool split = item["op"] == "split" && item.size() == 5 && item["tab"].toInt() > 0;
            if ((!tab && !split) || item["space"] != space || item["epoch"].toString().isEmpty()
                || !QRegularExpression("\\A[0-9a-f]{32}\\z").match(id).hasMatch()) return;
            request = item;
        }
        writable = true;
    }
    bool available() const { return writable && request.isEmpty(); }
    bool valid() const { return writable; }
    bool pending() const { return !request.isEmpty(); }
    const QJsonObject &original() const { return request; }
    QJsonObject inspection() const {
        auto query = request;
        query["op"] = "inspect";
        return query;
    }
    bool remember(const QJsonObject &item) {
        if (!available()) return false;
        const auto data = QJsonDocument(item).toJson(QJsonDocument::Compact);
        QSaveFile target(file);
        if (!target.open(QIODevice::WriteOnly) || target.write(data) != data.size()
            || !target.flush() || ::fsync(target.handle()) != 0 || !target.commit() || !syncDirectory()) {
            writable = false;
            return false;
        }
        request = item;
        return true;
    }
    bool clear() {
        if (!writable || !pending()) return false;
        writable = QFile::remove(file) && syncDirectory();
        request = {};
        return writable;
    }
    static void cut(const char *point) {
        if (qEnvironmentVariableIsSet("GENTRIX_DESKTOP_OBSERVE") && qgetenv("GENTRIX_CLIENT_CUT") == point)
            std::raise(SIGKILL);
    }
};

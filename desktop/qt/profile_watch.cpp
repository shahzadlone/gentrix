#include "profile.h"

#include <QCoreApplication>
#include <QDir>
#include <QFile>
#include <QFileInfo>
#include <QFileSystemWatcher>
#include <QJsonDocument>
#include <QJsonObject>
#include <QProcess>
#include <QSet>
#include <QStandardPaths>
#include <QTimer>
#include <sys/stat.h>
#include <utility>

QString profileFilePath()
{
    return QStandardPaths::writableLocation(QStandardPaths::GenericConfigLocation) + "/gentrix/gentrix.toml";
}

namespace {

// A directory event might only be an unrelated save, particularly when
// ~/.config/gentrix doesn't exist yet and we're watching its nearest ancestor.
struct Stamp {
    dev_t device = 0;
    ino_t inode = 0;
    qint64 seconds = 0, nanos = 0;
    QString target;
    bool operator==(const Stamp &) const = default;
};

Stamp observe(const QString &path)
{
    const QFileInfo info(path);
    struct stat s = {};
    if (::stat(QFile::encodeName(path).constData(), &s) != 0)
        return {0, 0, 0, 0, info.symLinkTarget()};
    return {s.st_dev, s.st_ino, s.st_ctim.tv_sec, s.st_ctim.tv_nsec, info.canonicalFilePath()};
}

QString nearestParent(const QString &path)
{
    auto parent = QFileInfo(path).absolutePath();
    while (!QFileInfo(parent).isDir() && parent != "/")
        parent = QFileInfo(parent).absolutePath();
    return parent;
}

using Result = std::function<void(const QJsonObject &, const QString &)>;

class ProfileWatch final : public QObject {
public:
    ProfileWatch(QObject *parent, std::function<bool()> blocked, Result result)
        : QObject(parent), blocked(std::move(blocked)), result(std::move(result))
    {
        debounce.setSingleShot(true);
        connect(&debounce, &QTimer::timeout, this, &ProfileWatch::read);
        connect(&files, &QFileSystemWatcher::fileChanged, this, [this] { request(); });
        connect(&files, &QFileSystemWatcher::directoryChanged, this, [this] {
            if (observe(path) != stamp)
                request();
            else
                arm(); // A missing intermediate directory may now exist.
        });
        arm();
        if (!watching)
            request();
    }

    void request()
    {
        ++revision;
        debounce.start(160);
    }

private:
    void arm()
    {
        const auto previous = stamp;
        stamp = observe(path);
        const bool present = stamp.inode != 0;
        seen |= present || !stamp.target.isEmpty();
        QSet<QString> wanted{nearestParent(path)};
        if (!stamp.target.isEmpty()) {
            wanted.insert(nearestParent(stamp.target));
            if (present)
                wanted.insert(stamp.target);
        }
        // The same name may now be a new inode. Replace the old watch rather
        // than relying on an editor's rename to generate a later file event.
        for (const auto &name : files.files() + files.directories()) {
            if (previous == stamp && wanted.remove(name))
                continue;
            files.removePath(name);
        }
        watching = wanted.isEmpty() || files.addPaths(wanted.values()).isEmpty();
    }

    void read()
    {
        if (running || blocked()) {
            debounce.start(100);
            return;
        }
        arm();
        running = true;
        auto *proc = new QProcess(QCoreApplication::instance());
        proc->setWorkingDirectory(QDir::homePath());
        proc->setStandardInputFile(QProcess::nullDevice());
        connect(this, &QObject::destroyed, proc, &QProcess::kill);
        connect(proc, &QProcess::finished, proc, &QObject::deleteLater);
        connect(proc, &QProcess::errorOccurred, proc, [proc](QProcess::ProcessError e) {
            if (e == QProcess::FailedToStart)
                proc->deleteLater();
        });
        connect(proc, &QProcess::errorOccurred, this, [this, issued = revision](QProcess::ProcessError e) {
            if (e == QProcess::FailedToStart)
                finish(issued, {}, "Cannot start the adjacent gentrix client");
        });
        connect(proc, &QProcess::finished, this, [this, proc, issued = revision](int code, QProcess::ExitStatus status) {
            if (code || status != QProcess::NormalExit) {
                finish(issued, {}, QString::fromUtf8(proc->readAllStandardError()).trimmed());
                return;
            }
            finish(issued, QJsonDocument::fromJson(proc->readAllStandardOutput()).object(), {});
        });
        QTimer::singleShot(5000, proc, &QProcess::kill);
        proc->start(QCoreApplication::applicationDirPath() + "/gentrix", {"config", "desktop", "--local-font"});
    }

    void finish(quint64 issued, const QJsonObject &data, QString error)
    {
        running = false;
        if (issued != revision)
            return;
        if (blocked() || observe(path) != stamp) {
            request();
            return;
        }
        const auto style = data["tabStyle"].toString();
        if (data["present"].isBool() && (style == "mini_maps" || style == "detailed_maps") &&
            data["appearance"].toObject()["theme"].isString() && data["keyboard"].toObject()["rules"].isArray()) {
            if (!seen || data["present"].toBool()) {
                result(data, watching ? QString() : "Profile watch unavailable · Use Refresh after edits.");
                return;
            }
            error = "Profile removed";
        }
        if (error.isEmpty())
            error = "No valid profile response";
        result({}, "Profile rejected · " + error + " · Window settings unchanged. Repair the file or retry with Refresh.");
    }

    const QString path = profileFilePath();
    QFileSystemWatcher files;
    QTimer debounce;
    Stamp stamp;
    quint64 revision = 0;
    bool running = false, watching = false, seen = false;
    std::function<bool()> blocked;
    Result result;
};
} // namespace

std::function<void()> watchProfile(QObject *parent, std::function<bool()> blocked, Result result)
{
    auto *watch = new ProfileWatch(parent, std::move(blocked), std::move(result));
    return [watch] { watch->request(); };
}

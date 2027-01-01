#pragma once
#include <QPlainTextEdit>
#include <functional>
#include <memory>
#include <optional>

class GuideBar;
class QObject;
class QString;
class QWidget;
class QJsonObject;

class ProfileDraft final : public QPlainTextEdit {
    Q_OBJECT
public:
    static constexpr int maxBytes = 256 * 1024;
    ProfileDraft();
    void load(const QString &text, const QByteArray &bytes);
    std::optional<QByteArray> bytes() const;
    quint64 revision() const { return version; }
    void chooseFile(const QString &title, const QString &filter);

signals:
    void failed(const QString &message);
    void fileReady();

private:
    void insertFromMimeData(const QMimeData *data) override;
    QByteArray original;
    quint64 version = 0, loaded = 0;
};

struct ProfileWindow {
    bool safeKeys;
    std::function<void(bool)> changeKeys;
    std::function<void(QWidget *, const QJsonObject &, bool)> inspect;
    std::function<void(QWidget *)> power;
};

std::unique_ptr<QWidget> makeSettings();
void openShortcutHelp(QWidget *parent, const QJsonObject &keyboard, bool safeKeys);
void openProfile(QWidget *parent, const QJsonObject &instance, std::function<void(const QJsonObject &)> applied,
                 const QString &setting, const QString &action, ProfileWindow window, GuideBar &guide);

void exportProfile(QWidget *parent, ProfileDraft *draft, const QByteArray &source);
void compareSetups(QWidget *parent, const QJsonObject &instance);

QString profileFilePath();

// The returned function requests a fresh read even if file watching failed.
std::function<void()> watchProfile(QObject *parent, std::function<bool()> blocked,
                                   std::function<void(const QJsonObject &, const QString &)> result);

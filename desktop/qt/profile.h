#pragma once
#include <QPlainTextEdit>
#include <functional>

class QObject;
class QString;
class QWidget;
class QJsonObject;

class ProfileDraft final : public QPlainTextEdit {
    Q_OBJECT
public:
    static constexpr int maxBytes = 256 * 1024;
    void chooseFile(const QString &title, const QString &filter);

signals:
    void failed(const QString &message);
    void wholePaste(const QByteArray &bytes);
    void fileReady(const QString &text, const QByteArray &bytes);

private:
    void insertFromMimeData(const QMimeData *data) override;
};

void openProfile(QWidget *parent, std::function<void(const QJsonObject &)> applied);

// The returned function requests a fresh read even if file watching failed.
std::function<void()> watchProfile(QObject *parent, std::function<bool()> blocked,
                                   std::function<void(const QJsonObject &, const QString &)> result);

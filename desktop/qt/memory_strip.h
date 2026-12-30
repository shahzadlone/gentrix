#pragma once

#include <QHash>
#include <optional>
#include <QJsonObject>
#include <QTimer>
#include <QWidget>

class QLabel;
class QPushButton;

// A separate observation interval from the process walk. Opening the
// breakdown never starts a second read or changes the selected task.
class MemoryStrip final : public QWidget {
public:
    MemoryStrip(const QJsonObject &owner, const QJsonObject &target = {});
    void reset();
    void display(const QJsonObject &sample);
    struct BuildCharge {
        int scopes = 0;
        std::optional<quint64> bytes = 0;
    };
    BuildCharge buildCharge(const QString &run) const;
    static bool inspectBuild(QWidget *parent, const QJsonObject &sample, const QJsonObject &origin, const QJsonObject &group);

private:
    void inspect();
    static void breakdown(QWidget *parent, const QJsonObject &sample, int initial, int level);
    const QJsonObject owner, target;
    QJsonObject sample;
    QHash<QString, BuildCharge> charges;
    QLabel *summary;
    QPushButton *details;
    QTimer clock;
};

#pragma once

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

private:
    void inspect();
    const QJsonObject owner, target;
    QJsonObject sample;
    QLabel *summary;
    QPushButton *details;
    QTimer clock;
};

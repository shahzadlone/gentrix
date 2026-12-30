#pragma once

#include "gentrix.h"
#include <QDialog>
#include <QJsonObject>
#include <functional>

class QCheckBox;
class QLabel;
class QPushButton;
class SizeControl;

// A snapshot is evidence, not authority. Only the terminal owning the
// original writer can initiate a voluntary release on its own channel.
class TerminalControls final : public QDialog {
public:
    using Release = std::function<void(std::function<void(bool)>)>;
    TerminalControls(QWidget *parent, GxView *view, SizeControl *sizing, bool temporary, Release release,
                     std::function<bool()> canAcknowledge);
    void modeChanged(bool writable);

private:
    QJsonObject scope() const;
    void sample();
    void offer(const QJsonObject &data);
    void yieldInput();
    void acknowledge();
    void resetChoice();
    QStringList pinned(QStringList command) const;

    GxView *const view;
    SizeControl *const sizing;
    const bool temporary;
    Release release;
    std::function<bool()> canAcknowledge;
    QJsonObject target;
    QString owner, interruption;
    QLabel *identity, *evidence, *notice;
    QCheckBox *clean;
    QPushButton *refresh, *apply, *ack;
    bool sending = false;
};

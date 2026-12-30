#pragma once

#include "gentrix.h"
#include <QDialog>
#include <QJsonObject>
#include <functional>
#include <optional>

class QCheckBox;
class QLabel;
class QPushButton;
class SizeControl;

// Document updates, not compositor timings. Rebuilding the same document
// after reading history must not erase a prior catch-up or count a new one.
struct FrameTrail {
    std::optional<uint64_t> displayed;
    uint64_t before = 0, after = 0;

    void display(uint64_t frame)
    {
        if (displayed && frame > *displayed && frame - *displayed > 1) {
            before = *displayed;
            after = frame;
        }
        displayed = frame;
    }
};

// A snapshot is evidence, not authority. Only the terminal owning the
// original writer can initiate a voluntary release on its own channel.
class TerminalControls final : public QDialog {
public:
    using Release = std::function<void(std::function<void(bool)>)>;
    TerminalControls(QWidget *parent, GxView *view, SizeControl *sizing, const FrameTrail &trail, bool temporary, Release release,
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
    const FrameTrail &trail;
    const bool temporary;
    Release release;
    std::function<bool()> canAcknowledge;
    QJsonObject target;
    QString owner, interruption;
    QLabel *identity, *progress, *evidence, *notice;
    QCheckBox *clean;
    QPushButton *refresh, *apply, *ack;
    bool sending = false;
};

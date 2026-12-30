#pragma once

#include "gentrix.h"
#include <QByteArray>
#include <QToolButton>

class QCheckBox;
class QDialog;
class QLabel;
class QPlainTextEdit;
class QPushButton;
class QSocketNotifier;
class QSpinBox;

class SizeControl final : public QToolButton {
public:
    SizeControl(QPlainTextEdit *screen, const QString &pane, bool observer);
    ~SizeControl() override;
    void project(GxView *view, const GxFrame &frame, bool held);
    void commitDivider();
    void setType(const QFont &type);
    void stepText(int steps);
    int textOverride() const { return localPixels; }
    void applyText(int pixels);
    bool controlling() const { return fd >= 0; }
    bool owns(const QString &sample) const { return controlling() && !generation.isEmpty() && generation == sample; }

private:
    enum class Pending { None, Grant, Resize, Release };
    bool available() const;
    void openDialog();
    void createDialog();
    void refresh();
    void updateChoice();
    void choose(QSize size);
    QSize estimate() const;
    void requestControl();
    void submit(QSize size);
    void receive();
    void lost();
    void stop();

    QPlainTextEdit *screen;
    const QString pane;
    const bool observer;
    GxView *view = nullptr;
    uint32_t mode = 0;
    bool held = false;
    QSize grid; // Latest verified screen, independent of the control channel.

    int fd = -1;
    QSocketNotifier *watch = nullptr;
    QByteArray line;
    Pending pending = Pending::None;
    QString generation, message;
    QSize confirmed, requested, queued;
    bool warning = false;

    QFont profileType;
    int localPixels = 0; // Zero follows the profile, including subsequent changes.
    QSpinBox *textSize = nullptr;
    QPushButton *resetText = nullptr;
    QDialog *dialog = nullptr;
    QLabel *actual, *hint, *status;
    QSpinBox *columns, *rows;
    QCheckBox *follow;
    QPushButton *request, *fit, *apply, *release, *closeButton;
};

#pragma once

#include "gentrix.h"
#include <QByteArray>
#include <QToolButton>

class ButtonActivation;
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
    void displayGrid(QSize size);
    QString dividerGrant() const { return canFitDivider() ? generation : QString(); }
    void commitDivider();
    void setType(const QFont &type, int padding);
    void stepText(int steps);
    int textOverride() const { return localPixels; }
    void applyText(int pixels);
    bool controlling() const { return fd >= 0; }
    QJsonObject localStatus() const;
    bool owns(const QString &sample) const { return controlling() && !generation.isEmpty() && generation == sample; }

private:
    enum class Pending { None, Grant, Resize, Release };
    class ViewerFit;
    bool canFitViewers() const;
    bool canFitDivider() const;
    bool available() const;
    void openDialog();
    void createDialog();
    void refresh();
    void updateChoice();
    bool eventFilter(QObject *watched, QEvent *event) override;
    void updateTextFit();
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
    int profilePadding;
    QSize displayed; // Review can pin a different grid from the live PTY.
    int fitPixels = 0;
    QPushButton *fitText = nullptr;
    QLabel *textHint = nullptr;
    int localPixels = 0; // Zero follows the profile, including subsequent changes.
    QSpinBox *textSize = nullptr;
    QPushButton *resetText = nullptr;
    QDialog *dialog = nullptr;
    ButtonActivation *activation = nullptr;
    QLabel *actual, *hint, *status;
    QSpinBox *columns, *rows;
    QCheckBox *follow;
    QPushButton *request, *fit, *fitViewers, *apply, *release, *closeButton;
};

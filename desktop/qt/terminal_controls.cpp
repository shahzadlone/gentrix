#include "terminal_controls.h"
#include "boot_clock.h"
#include "fetch.h"
#include "list_activation.h"
#include "sizing.h"

#include <QApplication>
#include <QCheckBox>
#include <QDateTime>
#include <QLabel>
#include <QPointer>
#include <QPushButton>
#include <QVBoxLayout>
#include <utility>

namespace {
QString grantLine(const QString &name, const QJsonObject &grant, bool here)
{
    const auto owner = grant["owner"];
    const QString who = owner.isNull() ? "No owner" : here ? "This view" : "Another view";
    return name + " · " + who + " · Generation " + grant["generation"].toString() +
           (owner.isString() ? "\nView " + owner.toString() : QString());
}
}

void FrameTrail::display(uint64_t frame)
{
    if (displayed == frame) return;
    if (displayed && frame > *displayed && frame - *displayed > 1) {
        before = *displayed;
        after = frame;
    }
    displayed = frame;
    shownUnixMs = QDateTime::currentMSecsSinceEpoch();
    shownBootMs = bootMillis();
}

QString FrameTrail::firstShown() const
{
    return "First shown " + QDateTime::fromMSecsSinceEpoch(shownUnixMs).toString("yyyy-MM-dd HH:mm:ss");
}

QString FrameTrail::sampleAge() const
{
    const auto age = shownBootMs ? bootAgeSeconds(*shownBootMs) : std::nullopt;
    return age ? QString("%1 s ago at check").arg(*age) : QString("Age unavailable");
}

TerminalControls::TerminalControls(QWidget *parent, GxView *view, SizeControl *sizing, const FrameTrail &trail,
                                   bool temporary, Release release, std::function<bool()> canAcknowledge)
    : QDialog(parent), view(view), sizing(sizing), trail(trail), temporary(temporary), release(std::move(release)),
      canAcknowledge(std::move(canAcknowledge))
{
    setAttribute(Qt::WA_WindowPropagation);
    setAttribute(Qt::WA_DeleteOnClose);
    setObjectName("terminalControls");
    setWindowTitle("Terminal controls · Local");
    resize(560, 415);
    auto *box = new QVBoxLayout(this);
    box->setSpacing(12);
    auto label = [box](const QString &name) {
        auto *item = new QLabel;
        item->setObjectName(name);
        item->setTextFormat(Qt::PlainText);
        item->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        item->setWordWrap(true);
        box->addWidget(item);
        return item;
    };
    identity = label("controlTarget");
    progress = label("controlFrames");
    evidence = label("controlEvidence");
    box->addStretch();
    notice = label("controlNotice");
    clean = new QCheckBox;
    clean->setObjectName("controlClean");
    box->addWidget(clean);
    auto *buttons = new QHBoxLayout;
    refresh = new QPushButton("Refresh");
    refresh->setObjectName("refreshControls");
    apply = new QPushButton("Release input");
    apply->setObjectName("releaseInput");
    ack = new QPushButton("Acknowledge interruption");
    ack->setObjectName("ackPaste");
    for (auto *button : {refresh, apply, ack}) {
        button->setAutoDefault(false);
        buttons->addWidget(button);
    }
    buttons->addStretch();
    auto *close = new QPushButton("Close");
    close->setDefault(true);
    buttons->addWidget(close);
    box->addLayout(buttons);
    connect(close, &QPushButton::clicked, this, &QDialog::reject);
    connect(refresh, &QPushButton::clicked, this, &TerminalControls::sample);
    auto *activation = new ButtonActivation(this);
    activation->setParent(this);
    connect(clean, &QCheckBox::toggled, this, [this, activation](bool checked) {
        activation->cancel();
        apply->setEnabled(checked && !owner.isEmpty());
        ack->setEnabled(checked && !interruption.isEmpty());
    });
    activation->bind(ack, [this] { acknowledge(); });
    activation->bind(apply, [this] { yieldInput(); });
    sample();
    open();
    close->setFocus();
}

QJsonObject terminalControlScope(const GxView *view)
{
    uint8_t buffer[1024];
    const auto n = gx_control_scope(view, buffer);
    return QJsonDocument::fromJson(QByteArray::fromRawData(reinterpret_cast<const char *>(buffer), n)).object();
}

void TerminalControls::resetChoice()
{
    owner.clear();
    interruption.clear();
    clean->setChecked(false);
    clean->hide();
    for (auto *button : {apply, ack}) {
        button->setEnabled(false);
        button->hide();
    }
}

QStringList TerminalControls::pinned(QStringList command) const
{
    const QString pane = target["pane"].toString();
    command.insert(1, temporary ? "temporary:" + pane : pane);
    command << "--target" << QString::fromUtf8(QJsonDocument(target).toJson(QJsonDocument::Compact));
    return command;
}

void TerminalControls::sample()
{
    resetChoice();
    evidence->clear();
    const auto local = terminalControlScope(view);
    progress->clear();
    target = local["target"].toObject();
    if (target.isEmpty()) {
        notice->setText("Waiting for the first verified screen. Refresh to check again.");
        return;
    }
    const auto pane = target["pane"].toString();
    identity->setText("Pane " + pane + " · Occupant " + target["occupant"].toString() + "\nRun " + target["run"].toString());
    QString frames = QString("This view · Displayed %1 · Received %2 · Last full transfer %3")
                         .arg(trail.displayed ? QString::number(*trail.displayed) : "—",
                              local["frame"].toString(), local["fullFrame"].toString());
    if (trail.displayed)
        frames += "\n" + trail.firstShown() + " · " + trail.sampleAge();
    if (trail.after)
        frames += QString("\nLast catch-up: %1 → %2 · Skipped intermediate frames, not a history check.")
                      .arg(trail.before).arg(trail.after);
    progress->setText(frames);
    refresh->setEnabled(false);
    notice->setText("Checking the original terminal…");
    fetch(this, pinned({"controls"}), [this](const QJsonObject &data) { offer(data); });
}

void TerminalControls::offer(const QJsonObject &data)
{
    refresh->setEnabled(true);
    const auto local = terminalControlScope(view);
    const auto grants = data["grants"].toObject();
    const auto input = grants["writer"].toObject(), size = grants["size"].toObject();
    const auto grid = data["size"].toObject();
    const auto valid = [](const QJsonObject &grant) {
        return (grant["owner"].isNull() || grant["owner"].isString()) && grant["generation"].isString();
    };
    if (data["target"] != target || local["target"] != target || !valid(input) || !valid(size) ||
        grid["cols"].toInt() <= 0 || grid["rows"].toInt() <= 0 || !data["eof"].isBool()) {
        notice->setText("No verified sample. The original terminal may have changed or disconnected. No controls changed.");
        return;
    }
    const bool writer = input["owner"].isString() && input["owner"] == local["writer"];
    const auto paste = data["paste"].toObject();
    const auto stopped = paste["interrupted"].toObject();
    const bool clear = paste["pending"] == false && paste["interrupted"].isNull();
    QString text = "Sample received " + QDateTime::currentDateTime().toString("HH:mm:ss") + " · Refresh to check again\n\n" +
                   grantLine("Input", input, writer) + "\n\n" +
                   grantLine(QString("Size %1×%2").arg(grid["cols"].toInt()).arg(grid["rows"].toInt()), size,
                             sizing->owns(size["generation"].toString()));
    const auto modes = data["modes"].toObject();
    const int flags = modes["kittyFlags"].toInt(-1);
    if (modes["bracketedPaste"].isBool() && modes["applicationCursor"].isBool() &&
        modes["alternate"].isBool() && flags >= 0 && flags <= 255) {
        text += QString("\n\n%1 · %2 · %3 · %4")
                    .arg(modes["alternate"].toBool() ? "Alternate screen" : "Primary screen",
                         modes["bracketedPaste"].toBool() ? "Bracketed paste" : "Plain paste",
                         modes["applicationCursor"].toBool() ? "Application arrows" : "Normal arrows",
                         flags ? QString("Kitty flags %1").arg(flags) : QString("Legacy keys"));
    } else {
        text += "\n\nInput modes unavailable · Paste checked separately";
    }
    if (!stopped.isEmpty()) {
        text += QString("\n\nPaste interrupted · %1 of %2 bytes reported · Generation %3%4")
                    .arg(stopped["written"].toInt()).arg(stopped["total"].toInt()).arg(stopped["generation"].toString())
                    .arg(stopped["uncertain"].toBool() ? " · Delivery uncertain" : "");
    } else {
        text += clear ? "\n\nPaste · No interruption reported" : paste["pending"].toBool() ? "\n\nPaste pending" : "\n\nPaste state unknown";
    }
    evidence->setText(text);
    if (!stopped.isEmpty() && paste["pending"] == false && input["owner"].isNull() &&
        stopped["generation"] == input["generation"] && canAcknowledge()) {
        interruption = stopped["generation"].toString();
        notice->setText("The program may have received part of the paste. Acknowledging removes this block on new writers and parking. It does not undo, resend or request input.");
        clean->setText("I inspected the program after this interruption");
        clean->show();
        ack->show();
    } else if (paste["pending"].toBool()) {
        notice->setText("Paste delivery or framing is pending. Do not resend. Refresh after the program drains input.");
    } else if (!clear) {
        notice->setText("Do not resend. Inspect the program. Once the writer is gone, check again in a connected, editable desk outside Review.");
    } else if (data["eof"].toBool()) {
        notice->setText("Output closed. This review does not restart the program.");
    } else if (!writer) {
        notice->setText("Input and size are independent. A request cannot take control from another view. This check changes neither.");
    } else if (!local["idle"].toBool() || !release) {
        notice->setText("Finish pending input and leave Review before releasing. Reopen to check again.");
    } else {
        owner = input["owner"].toString();
        clean->setText("I finished or cleared any draft in the program");
        notice->setText("Release lets another view request input. It does not erase typed text, stop the job or release size control. Gentrix cannot verify a draft inside the program.");
        clean->show();
        apply->show();
    }
}

void TerminalControls::modeChanged(bool writable)
{
    if (sending || ((owner.isEmpty() || writable) && (interruption.isEmpty() || canAcknowledge()))) return;
    resetChoice();
    notice->setText("Input control changed. Refresh to inspect the current owner.");
}

void TerminalControls::acknowledge()
{
    if (sending || interruption.isEmpty() || !clean->isChecked()) return;
    if (QApplication::activeModalWidget() != this || !canAcknowledge() || terminalControlScope(view)["target"] != target) {
        resetChoice();
        notice->setText("Terminal changed. Nothing submitted. Refresh to check again.");
        return;
    }
    // Never use a newly sampled generation as authority for this gesture.
    const auto args = pinned({"ack-paste", interruption});
    sending = true;
    resetChoice();
    refresh->setEnabled(false);
    notice->setText("Waiting for acknowledgment… If you close now, check the result before acting again.");
    fetch(this, args, [this](const QJsonObject &result) {
        sending = false;
        refresh->setEnabled(true);
        evidence->clear();
        const auto refused = result["refused"].toString();
        if (result.size() == 1 && result["accepted"].isObject() && result["accepted"].toObject().isEmpty())
            notice->setText("Interruption acknowledged. No input requested or resent. Refresh to check the current writer.");
        else if (refused == "busy" || refused == "stale")
            notice->setText("Acknowledgment refused. The interruption or owner changed. Refresh and inspect again.");
        else
            notice->setText("Acknowledgment unconfirmed. Nothing retried. Refresh to check paste state before acting again.");
    });
}

void TerminalControls::yieldInput()
{
    const auto local = terminalControlScope(view);
    if (QApplication::activeModalWidget() != this || sending || owner.isEmpty() || !clean->isChecked() ||
        local["writer"] != owner || !local["idle"].toBool()) {
        modeChanged(false);
        return;
    }
    sending = true;
    refresh->setEnabled(false);
    clean->setEnabled(false);
    apply->setEnabled(false);
    notice->setText("Waiting for confirmation of input release…");
    release([dialog = QPointer<TerminalControls>(this)](bool ok) {
        if (!dialog) return;
        dialog->sending = false;
        dialog->refresh->setEnabled(true);
        dialog->resetChoice();
        dialog->clean->setEnabled(true);
        dialog->evidence->clear();
        dialog->notice->setText(ok ? "Input released. Other views must request their own grant. Refresh to check ownership."
                                  : "Release not confirmed. Check ownership and delivery before continuing. Nothing retried.");
    });
}

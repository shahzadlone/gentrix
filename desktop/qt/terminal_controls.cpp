#include "terminal_controls.h"
#include "fetch.h"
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

TerminalControls::TerminalControls(QWidget *parent, GxView *view, SizeControl *sizing, bool temporary, Release release)
    : QDialog(parent), view(view), sizing(sizing), temporary(temporary), release(std::move(release))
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
    evidence = label("controlEvidence");
    box->addStretch();
    notice = label("controlNotice");
    clean = new QCheckBox("I finished or cleared any draft in the program");
    clean->setObjectName("controlClean");
    box->addWidget(clean);
    auto *buttons = new QHBoxLayout;
    refresh = new QPushButton("Refresh");
    refresh->setObjectName("refreshControls");
    apply = new QPushButton("Release input");
    apply->setObjectName("releaseInput");
    for (auto *button : {refresh, apply}) {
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
    connect(clean, &QCheckBox::toggled, apply, &QPushButton::setEnabled);
    connect(apply, &QPushButton::clicked, this, &TerminalControls::yieldInput);
    sample();
    open();
    close->setFocus();
}

QJsonObject TerminalControls::scope() const
{
    uint8_t buffer[1024];
    const auto n = gx_control_scope(view, buffer);
    return QJsonDocument::fromJson(QByteArray::fromRawData(reinterpret_cast<const char *>(buffer), n)).object();
}

void TerminalControls::sample()
{
    owner.clear();
    clean->setChecked(false);
    clean->hide();
    apply->hide();
    apply->setEnabled(false);
    evidence->clear();
    const auto target = scope()["target"].toObject();
    if (target.isEmpty()) {
        notice->setText("Waiting for the first verified screen. Refresh to check again.");
        return;
    }
    const auto pane = target["pane"].toString();
    identity->setText("Pane " + pane + " · Occupant " + target["occupant"].toString() + "\nRun " + target["run"].toString());
    refresh->setEnabled(false);
    notice->setText("Checking the original terminal…");
    fetch(this, {"controls", temporary ? "temporary:" + pane : pane, "--target",
                 QString::fromUtf8(QJsonDocument(target).toJson(QJsonDocument::Compact))},
          [this](const QJsonObject &data) { offer(data); });
}

void TerminalControls::offer(const QJsonObject &data)
{
    refresh->setEnabled(true);
    const auto local = scope();
    const auto grants = data["grants"].toObject();
    const auto input = grants["writer"].toObject(), size = grants["size"].toObject();
    const auto grid = data["size"].toObject();
    const auto valid = [](const QJsonObject &grant) {
        return (grant["owner"].isNull() || grant["owner"].isString()) && grant["generation"].isString();
    };
    if (local.isEmpty() || data["target"] != local["target"] || !valid(input) || !valid(size) ||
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
    if (!stopped.isEmpty()) {
        text += QString("\n\nPaste interrupted · %1 of %2 bytes reported · Generation %3%4")
                    .arg(stopped["written"].toInt()).arg(stopped["total"].toInt()).arg(stopped["generation"].toString())
                    .arg(stopped["uncertain"].toBool() ? " · Delivery uncertain" : "");
    } else {
        text += clear ? "\n\nPaste · No interruption reported" : paste["pending"].toBool() ? "\n\nPaste pending" : "\n\nPaste state unknown";
    }
    evidence->setText(text);
    if (data["eof"].toBool()) {
        notice->setText("Output closed. This review does not restart the program.");
    } else if (!clear) {
        notice->setText("Do not resend a paste. Inspect the program and check gentrix paste-status before changing writers.");
    } else if (!writer) {
        notice->setText("Input and size are independent. A request cannot take control from another view. This check changes neither.");
    } else if (!local["idle"].toBool() || !release) {
        notice->setText("Finish pending input and leave Review before releasing. Reopen to check again.");
    } else {
        owner = input["owner"].toString();
        notice->setText("Release lets another view request input. It does not erase typed text, stop the job or release size control. Gentrix cannot verify a draft inside the program.");
        clean->show();
        apply->show();
    }
}

void TerminalControls::lostWriter()
{
    if (owner.isEmpty() || releasing) return;
    owner.clear();
    clean->setChecked(false);
    clean->hide();
    apply->hide();
    notice->setText("Input control changed. Refresh to inspect the current owner.");
}

void TerminalControls::yieldInput()
{
    const auto local = scope();
    if (QApplication::activeModalWidget() != this || releasing || owner.isEmpty() || !clean->isChecked() ||
        local["writer"] != owner || !local["idle"].toBool()) {
        lostWriter();
        return;
    }
    releasing = true;
    refresh->setEnabled(false);
    clean->setEnabled(false);
    apply->setEnabled(false);
    notice->setText("Waiting for confirmation of input release…");
    release([dialog = QPointer<TerminalControls>(this)](bool ok) {
        if (!dialog) return;
        dialog->owner.clear();
        dialog->releasing = false;
        dialog->refresh->setEnabled(true);
        dialog->clean->hide();
        dialog->clean->setEnabled(true);
        dialog->apply->hide();
        dialog->evidence->clear();
        dialog->notice->setText(ok ? "Input released. Other views must request their own grant. Refresh to check ownership."
                                  : "Release not confirmed. Check ownership and delivery before continuing. Nothing retried.");
    });
}

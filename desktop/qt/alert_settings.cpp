#include "alert_settings.h"
#include "colors.h"
#include "draft_request.h"
#include "list_activation.h"
#include "profile.h"

#include <QCheckBox>
#include <QComboBox>
#include <QFormLayout>
#include <QLabel>
#include <QSpinBox>
#include <QTimeEdit>
#include <QVBoxLayout>
#include <climits>

namespace {
using Staged = std::function<void(const QByteArray &)>;

class AlertSettings final : public QDialog {
public:
    AlertSettings(QWidget *parent, const QByteArray &draft, Staged staged)
        : QDialog(parent), draft(draft), staged(std::move(staged))
    {
        setObjectName("alertSettings");
        setWindowTitle("Alerts · Question delivery");
        setAttribute(Qt::WA_WindowPropagation);
        setAttribute(Qt::WA_DeleteOnClose);
        resize(530, 410);
        deskStyle(this, R"(
            QSpinBox, QTimeEdit, QComboBox { background: palette(base); border: 1px solid palette(mid); padding: 5px; }
            QSpinBox:focus, QTimeEdit:focus, QComboBox:focus { border-color: palette(bright-text); }
            QPushButton#stageAlerts:enabled { background: palette(alternate-base); color: palette(link); }
        )");
        auto *box = new QVBoxLayout(this);
        auto *help = new QLabel("These settings never start checks. Choose Start under Question Inbox → Delivery in each window. "
                                "The badge counts active questions even when summaries are quiet.");
        help->setWordWrap(true);
        box->addWidget(help);
        auto *form = new QFormLayout(body);
        form->setContentsMargins(0, 8, 0, 8);
        form->setFieldGrowthPolicy(QFormLayout::AllNonFixedFieldsGrow);
        mode->setObjectName("alertMode");
        mode->addItem("Quiet badge", "badges");
        mode->addItem("Badge and grouped summaries", "grouped");
        form->addRow("&Delivery", mode);
        questions->setObjectName("alertQuestions");
        form->addRow(questions);
        interval->setObjectName("alertGrouping");
        interval->setRange(0, INT_MAX);
        interval->setSuffix(" ms");
        interval->setSpecialValueText("One check at a time");
        form->addRow("&Group arrivals for", interval);
        quiet->setObjectName("alertQuiet");
        form->addRow(quiet);
        auto *hours = new QHBoxLayout;
        for (auto *clock : {from, until}) {
            clock->setObjectName(clock == from ? "alertFrom" : "alertUntil");
            clock->setDisplayFormat("HH:mm");
            clock->setAccessibleName(clock == from ? "Start quiet hours" : "End quiet hours");
            if (clock == until) hours->addWidget(new QLabel("until"));
            hours->addWidget(clock, 1);
            connect(clock, &QTimeEdit::timeChanged, this, &AlertSettings::changed);
        }
        form->addRow("Local time", hours);
        box->addWidget(body);
        box->addStretch();
        status->setObjectName("alertStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        box->addWidget(status);
        auto *bar = new QHBoxLayout;
        auto *cancel = new QPushButton("Cancel");
        cancel->setAutoDefault(false);
        stage->setObjectName("stageAlerts");
        stage->setAutoDefault(false);
        bar->addStretch();
        bar->addWidget(cancel);
        bar->addWidget(stage);
        box->addLayout(bar);
        connect(mode, &QComboBox::currentIndexChanged, this, &AlertSettings::changed);
        connect(questions, &QCheckBox::toggled, this, &AlertSettings::changed);
        connect(quiet, &QCheckBox::toggled, this, &AlertSettings::changed);
        connect(interval, &QSpinBox::valueChanged, this, &AlertSettings::changed);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        activation.bind(stage, [this] { request(true); });
        request(false);
    }

private:
    QJsonObject settings() const
    {
        const auto range = from->time().toString("HH:mm") + '-' + until->time().toString("HH:mm");
        return {{"alerts", mode->currentData().toString()}, {"questions", questions->isChecked() ? "on" : "off"},
                {"coalesce_ms", interval->value()}, {"quiet_hours", quiet->isChecked() ? range : "off"}};
    }

    void changed()
    {
        if (!body->isEnabled()) return;
        activation.cancel();
        for (auto *clock : {from, until}) clock->setEnabled(quiet->isChecked());
        const bool valid = !quiet->isChecked() || from->time() != until->time();
        stage->setEnabled(valid && settings() != original);
        const bool grouped = mode->currentData() == "grouped" && questions->isChecked();
        status->setText(!valid ? "Choose different start and end times, or turn off quiet hours." :
            QString(grouped ? "Brief summaries" : "Badge only") +
            (grouped && quiet->isChecked() && from->time() > until->time() ? " · Quiet hours cross midnight" : "") +
            ". Review changes in the draft, then Apply in Settings to save. Other notification routes stay unchanged.");
    }

    void request(bool review)
    {
        body->setEnabled(false);
        stage->setEnabled(false);
        status->setText("Checking the local profile draft…");
        QStringList args{"alerts"};
        if (review) {
            const auto value = settings();
            for (auto it = value.begin(); it != value.end(); ++it)
                if (it.value() != original.value(it.key())) args << it.key() + '=' + it.value().toVariant().toString();
        }
        requestDraft(this, args, draft, [this, review](const QJsonObject &data, const QString &error) {
            const auto value = data["delivery"].toObject();
            const auto source = data["source"].toString().toUtf8();
            if (!review && error.isEmpty()) {
                mode->setCurrentIndex(mode->findData(value["alerts"].toString()));
                questions->setChecked(value["questions"] == "on");
                interval->setValue(value["coalesce_ms"].toInt());
                const auto hours = value["quiet_hours"].toString();
                quiet->setChecked(hours != "off");
                if (quiet->isChecked()) {
                    from->setTime(QTime::fromString(hours.left(5), "HH:mm"));
                    until->setTime(QTime::fromString(hours.mid(6), "HH:mm"));
                }
            }
            if (!error.isEmpty() || !data["source"].isString() || source.size() > ProfileDraft::maxBytes ||
                (review ? source.isEmpty() || source == draft : source != draft) || value != settings()) {
                body->setEnabled(review);
                stage->setEnabled(review);
                status->setText(error.isEmpty() ? "No matching alert settings. Draft unchanged." : error);
                return;
            }
            if (review) {
                accept();
                staged(source);
                return;
            }
            original = value;
            body->setEnabled(true);
            changed();
            mode->setFocus();
        });
    }

    const QByteArray draft;
    Staged staged;
    QJsonObject original;
    ButtonActivation activation{this};
    QWidget *body = new QWidget;
    QComboBox *mode = new QComboBox;
    QCheckBox *questions = new QCheckBox("Include &questions in grouped summaries");
    QSpinBox *interval = new QSpinBox;
    QCheckBox *quiet = new QCheckBox("Use &quiet hours");
    QTimeEdit *from = new QTimeEdit(QTime(22, 0)), *until = new QTimeEdit(QTime(7, 30));
    QLabel *status = new QLabel;
    QPushButton *stage = new QPushButton("Review changes");
};
} // namespace

void editAlerts(QWidget *parent, const QByteArray &draft, Staged staged)
{
    (new AlertSettings(parent, draft, std::move(staged)))->open();
}

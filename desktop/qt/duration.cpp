#include "duration.h"
#include "colors.h"
#include "draft_request.h"
#include "profile.h"

#include <QComboBox>
#include <QDialog>
#include <QKeyEvent>
#include <QLabel>
#include <QLineEdit>
#include <QPushButton>
#include <QSignalBlocker>
#include <QVBoxLayout>
#include <climits>
#include <utility>

RecoveryDuration::RecoveryDuration(const QString &id, const QString &name)
    : number(new QLineEdit), unit(new QComboBox), minus(new QPushButton("−")), plus(new QPushButton("+"))
{
    deskStyle(this, R"(
        QLineEdit, QComboBox { background: palette(base); border: 1px solid palette(mid);
            padding: 5px; min-height: 28px; selection-background-color: palette(highlight);
            selection-color: palette(highlighted-text); }
        QLineEdit:focus, QComboBox:focus { border-color: palette(bright-text); }
        QLineEdit:disabled, QComboBox:disabled { color: palette(shadow); }
        QPushButton { min-width: 36px; padding: 0; font-size: 18px; }
    )");
    auto *row = new QHBoxLayout(this);
    row->setContentsMargins(0, 0, 0, 0);
    row->addWidget(minus);
    row->addWidget(number);
    row->addWidget(plus);
    row->addWidget(unit);
    minus->setObjectName(id + "Minus");
    plus->setObjectName(id + "Plus");
    minus->setAccessibleName("Decrease " + name.toLower() + " duration");
    plus->setAccessibleName("Increase " + name.toLower() + " duration");
    for (auto *button : {minus, plus}) {
        button->setAutoDefault(false);
        button->setAutoRepeat(true);
    }
    number->setObjectName(id + "Duration");
    number->setAccessibleName(name + " duration");
    number->setAccessibleDescription("Enter a whole number. Up increases and Down decreases by one.");
    number->setInputMethodHints(Qt::ImhDigitsOnly);
    setFocusProxy(unit);
    number->setAlignment(Qt::AlignCenter);
    number->setMinimumWidth(number->fontMetrics().horizontalAdvance("0000000000") + 20);
    number->installEventFilter(this);
    unit->setObjectName(id + "Unit");
    unit->setAccessibleName(name + " duration unit");
    unit->addItem("Seconds", 1);
    unit->addItem("Minutes", 60);
    unit->addItem("Hours", 3600);
    unit->addItem("Unlimited", 0);
    connect(minus, &QPushButton::clicked, this, [this] { step(-1); });
    connect(plus, &QPushButton::clicked, this, [this] { step(1); });
    connect(number, &QLineEdit::textChanged, this, &RecoveryDuration::refresh);
    connect(unit, &QComboBox::currentIndexChanged, this, [this] {
        const QSignalBlocker block(number);
        if (!unit->currentData().toInt()) {
            held = number->text();
            number->clear();
            number->setPlaceholderText("No timer");
        } else if (!number->placeholderText().isEmpty()) {
            number->setPlaceholderText({});
            number->setText(held);
        }
        refresh();
    });
}

void RecoveryDuration::load(QJsonValue value)
{
    unit->setCurrentIndex(0);
    number->setText(QString::number(value.toInt(600)));
    if (value.isString())
        unit->setCurrentIndex(3);
    refresh();
}

int RecoveryDuration::maximum() const
{
    return INT_MAX / qMax(1, unit->currentData().toInt());
}

// Keep an invalid edit visible, including on blur. Never submit a previous
// acceptable value or the accepted prefix of an overflowing paste.
int RecoveryDuration::amount() const
{
    int value = 0;
    for (const auto c : number->text()) {
        const int digit = c.unicode() - '0';
        if (digit < 0 || digit > 9 || value > (INT_MAX - digit) / 10)
            return 0;
        value = 10 * value + digit;
    }
    return value;
}

QJsonValue RecoveryDuration::seconds() const
{
    const int scale = unit->currentData().toInt();
    if (!scale)
        return "unlimited";
    const int value = amount();
    if (!value || value > maximum())
        return QJsonValue::Undefined;
    return value * scale;
}

QString RecoveryDuration::preview(const QString &timed, const QString &unlimited) const
{
    const auto value = seconds();
    if (value.isUndefined())
        return QString("Enter a whole number from 1 to %1 for this unit.").arg(maximum());
    if (value.isString())
        return unlimited;
    return timed.arg(value.toInt() == 1 ? QString("1 second") : QString("%1 seconds").arg(value.toInt()));
}

void RecoveryDuration::refresh()
{
    const bool timed = unit->currentData().toInt() != 0;
    const int value = amount();
    number->setEnabled(timed);
    minus->setEnabled(timed && value > 1);
    plus->setEnabled(timed && value && value < maximum());
    emit changed();
}

void RecoveryDuration::step(int delta)
{
    if ((delta < 0 ? minus : plus)->isEnabled()) {
        number->setText(QString::number(amount() + delta));
        number->selectAll();
    }
}

bool RecoveryDuration::eventFilter(QObject *object, QEvent *event)
{
    if (object == number && event->type() == QEvent::KeyPress) {
        const auto *key = static_cast<QKeyEvent *>(event);
        if (!key->modifiers() && (key->key() == Qt::Key_Up || key->key() == Qt::Key_Down)) {
            step(key->key() == Qt::Key_Up ? 1 : -1);
            return true;
        }
    }
    return QWidget::eventFilter(object, event);
}

namespace {
using Staged = std::function<void(const QByteArray &)>;

class RecoverySettings final : public QDialog {
public:
    RecoverySettings(QWidget *parent, const QByteArray &draft, Staged staged)
        : QDialog(parent), draft(draft), staged(std::move(staged))
    {
        setWindowTitle("Recovery defaults");
        setObjectName("recoverySettings");
        setAttribute(Qt::WA_WindowPropagation);
        setAttribute(Qt::WA_DeleteOnClose);
        resize(500, 450);
        deskStyle(this, R"(
            QLabel[heading=true] { font-weight: 600; }
            QLabel#recoveryStatus { color: palette(light); }
            QPushButton#stageRecovery:enabled { background: palette(alternate-base); color: palette(link); }
        )");
        auto *layout = new QVBoxLayout(this);
        auto *content = new QVBoxLayout(body);
        content->setContentsMargins(0, 0, 0, 0);
        const auto section = [this, content](const QString &heading, RecoveryDuration *clock, QLabel *note) {
            auto *title = new QLabel(heading);
            title->setProperty("heading", true);
            content->addWidget(title);
            content->addWidget(clock);
            note->setWordWrap(true);
            content->addWidget(note);
            connect(clock, &RecoveryDuration::changed, this, &RecoverySettings::changed);
        };
        section("1   Parked tabs", park, deadline);
        content->addSpacing(10);
        section("2   Empty Bay · profile only", bay, grace);
        auto *help = new QLabel("Bay hosting is unavailable here. Its clock starts only after the last job ends and the Bay is verified empty. Parking a tab does not start it.");
        help->setWordWrap(true);
        content->addWidget(help);
        auto *restore = new QPushButton("Restore defaults");
        restore->setObjectName("restoreRecovery");
        restore->setAutoDefault(false);
        content->addWidget(restore, 0, Qt::AlignLeft);
        layout->addWidget(body);
        layout->addStretch();
        status->setObjectName("recoveryStatus");
        status->setTextFormat(Qt::PlainText);
        status->setWordWrap(true);
        layout->addWidget(status);
        auto *buttons = new QHBoxLayout;
        buttons->addStretch();
        auto *cancel = new QPushButton("Cancel");
        cancel->setAutoDefault(false);
        buttons->addWidget(cancel);
        stage->setObjectName("stageRecovery");
        stage->setAutoDefault(false);
        buttons->addWidget(stage);
        layout->addLayout(buttons);
        connect(restore, &QPushButton::clicked, this, [this] { park->load(600); bay->load(600); });
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(stage, &QPushButton::clicked, this, [this] { request(true); });
        request(false);
    }

private:
    QJsonObject settings() const
    {
        return {{"park_seconds", park->seconds()}, {"bay_empty_seconds", bay->seconds()}};
    }

    void changed()
    {
        if (!body->isEnabled())
            return;
        deadline->setText(park->preview("Review %1 after parking. Jobs keep running.", "No review deadline. Jobs keep running."));
        grace->setText(bay->preview("Wait at least %1 before a checkpoint and stop.", "Never stop an empty Bay on a timer."));
        stage->setEnabled(!park->seconds().isUndefined() && !bay->seconds().isUndefined() && settings() != original);
        status->setText("Review stages these defaults in the draft. Apply in Settings to save. Existing holds keep their deadlines.");
    }

    void request(bool review)
    {
        body->setEnabled(false);
        stage->setEnabled(false);
        status->setText("Checking the profile draft locally…");
        QStringList args{"recovery"};
        if (review) {
            const auto value = settings();
            for (auto it = value.begin(); it != value.end(); ++it)
                if (it.value() != original.value(it.key()))
                    args << it.key() + '=' + it.value().toVariant().toString();
        }
        requestDraft(this, args, draft, [this, review](const QJsonObject &data, const QString &error) {
            const auto value = data["navigation"].toObject();
            const auto source = data["source"].toString().toUtf8();
            if (!review && error.isEmpty()) {
                park->load(value["park_seconds"]);
                bay->load(value["bay_empty_seconds"]);
            }
            if (!error.isEmpty() || !data["source"].isString() || source.size() > ProfileDraft::maxBytes ||
                (review ? source.isEmpty() || source == draft : source != draft) || value != settings()) {
                body->setEnabled(review);
                stage->setEnabled(review);
                status->setText(error.isEmpty() ? "No matching recovery settings. Draft unchanged." : error);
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
            park->setFocus();
        });
    }

    QByteArray draft;
    Staged staged;
    QJsonObject original;
    QWidget *body = new QWidget;
    RecoveryDuration *park = new RecoveryDuration("park", "Parking");
    RecoveryDuration *bay = new RecoveryDuration("bayEmpty", "Empty Bay");
    QLabel *deadline = new QLabel, *grace = new QLabel, *status = new QLabel;
    QPushButton *stage = new QPushButton("Review changes");
};
} // namespace

void editRecovery(QWidget *parent, const QByteArray &draft, Staged staged)
{
    (new RecoverySettings(parent, draft, std::move(staged)))->open();
}

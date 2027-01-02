#include "question_delivery.h"
#include "announce.h"
#include "fetch.h"
#include "list_activation.h"
#include "lifecycle.h"
#include "palette.h"
#include "scene.h"

#include <QCryptographicHash>
#include <QJsonArray>
#include <QJsonDocument>
#include <QPainter>
#include <QRegularExpression>
#include <QVBoxLayout>

namespace {

bool reviewingInbox()
{
    for (auto *layer = QApplication::activeModalWidget(); layer; layer = layer->parentWidget()) {
        if (layer->objectName() == "gentsInbox" || layer->objectName() == "gentsQuestions") return true;
    }
    return false;
}

} // namespace

QuestionDelivery::QuestionDelivery(DeskScene *scene) : scene(scene)
{
    setObjectName("questionBadge");
    setMinimumHeight(fontMetrics().height() + 12);
    pulse.setObjectName("questionPulse");
    connect(scene, &DeskScene::motionChanged, this, &QuestionDelivery::settle);
    connect(&pulse, &QVariantAnimation::valueChanged, this, [this] { update(); });
    setFocusPolicy(Qt::TabFocus);
    hide();
    for (auto *timer : {&next, &group, &expire}) timer->setSingleShot(true);
    connect(&next, &QTimer::timeout, this, &QuestionDelivery::check);
    expire.setObjectName("questionExpiry");
    expire.setTimerType(Qt::PreciseTimer);
    connect(&expire, &QTimer::timeout, this, &QuestionDelivery::dismiss);
    connect(&group, &QTimer::timeout, this, [this] {
        // A long grouping interval, snooze or suspension can invalidate
        // every pending route. Recheck before announcing even a count.
        due = true;
        if (!reader) check();
    });
    connect(qApp, &QApplication::focusChanged, this, [this] {
        if ((!pending.isEmpty() || !shown.isEmpty()) && reviewingInbox()) {
            cancelSummary();
            render();
        } else if (!shown.isEmpty()) updateExpiry();
    });
}

void QuestionDelivery::settle()
{
    if (pulse.state() == QAbstractAnimation::Stopped) return;
    pulse.stop();
    update();
}

void QuestionDelivery::enterEvent(QEnterEvent *event)
{
    hovered = true;
    updateExpiry();
    QToolButton::enterEvent(event);
}

void QuestionDelivery::leaveEvent(QEvent *event)
{
    hovered = false;
    updateExpiry();
    QToolButton::leaveEvent(event);
}

void QuestionDelivery::hideEvent(QHideEvent *event)
{
    hovered = false;
    settle();
    QToolButton::hideEvent(event);
    updateExpiry();
}

// Pause just the presentation clock. Sampling, grouping and withdrawal of
// revisions must continue even if the pointer never leaves the badge.
void QuestionDelivery::updateExpiry()
{
    if (shown.isEmpty()) {
        expire.stop();
        remaining = 0;
    } else if (inspecting || (isVisible() && (hovered || hasFocus()))) {
        if (expire.isActive()) {
            remaining = expire.remainingTime();
            expire.stop();
        }
    } else if (!expire.isActive()) {
        expire.start(remaining);
    }
}

void QuestionDelivery::dismiss()
{
    shown.clear();
    render();
}

void QuestionDelivery::paintEvent(QPaintEvent *event)
{
    QToolButton::paintEvent(event);
    if (pulse.state() == QAbstractAnimation::Stopped) return;
    QPainter p(this);
    paintQuestionPulse(p, rect(), palette().link().color(), pulse.currentValue().toDouble(), scene->effectiveMotion() == "Subtle");
}

bool QuestionDelivery::quietAt(QTime now, QTime from, QTime until)
{
    if (!from.isValid() || !until.isValid()) return false;
    return from < until ? now >= from && now < until : now >= from || now < until;
}

bool QuestionDelivery::muted() const
{
    const auto hours = policy["quietHours"].toString();
    return !policy["grouped"].toBool() || reviewingInbox() ||
        quietAt(QTime::currentTime(), QTime::fromString(hours.left(5), "HH:mm"), QTime::fromString(hours.mid(6), "HH:mm"));
}

void QuestionDelivery::configure(const QJsonObject &profile)
{
    if (policy == profile) return;
    policy = profile;
    cancelSummary();
    render();
}

void QuestionDelivery::cancelSummary()
{
    group.stop();
    expire.stop();
    due = false;
    pending.clear();
    shown.clear();
}

void QuestionDelivery::stop()
{
    next.stop();
    cancelSummary();
    delete std::exchange(reader, nullptr);
    owner = {};
    source.clear();
    active.clear();
    status.clear();
    verified = paused = false;
    emit sessions({}, false, false);
    render();
}

void QuestionDelivery::check()
{
    if (reader || owner.isEmpty()) return;
    next.stop();
    reader = new QObject(this);
    render();
    QStringList args{"gents", "inbox", "--delivery"};
    if (groupedPins) args << "--by-session";
    args << "--instance" << owner["boot"].toString() << owner["keeper"].toString();
    fetch(reader, args, [this, grouped = groupedPins](const QJsonObject &data) {
        std::exchange(reader, nullptr)->deleteLater();
        receive(data, grouped);
    });
}

QString DeliverySample::sourceFor(const QJsonObject &scope)
{
    // Same ordered, ASCII-only issuer tuple as gentrix gents inbox --delivery.
    QCryptographicHash digest(QCryptographicHash::Sha256);
    digest.addData(QByteArrayLiteral("gentrix.v1.inbox-source\0"));
    digest.addData(QJsonDocument(QJsonArray{scope["installation"], scope["nodeDid"]}).toJson(QJsonDocument::Compact));
    return QString::fromLatin1(digest.result().toHex());
}

DeliverySample DeliverySample::parse(const QJsonObject &data, const QJsonObject &owner, bool grouped, const QString &expected)
{
    static const QRegularExpression digest("\\A[0-9a-f]{64}\\z");
    DeliverySample sample;
    sample.source = data["source"].toString();
    if (data["instance"] != owner || !digest.match(sample.source).hasMatch()) return {};
    if (!expected.isEmpty() && expected != sample.source) {
        sample.replaced = true;
        return sample;
    }
    const auto list = data["active"].toArray();
    sample.snoozed = data["snoozed"].toInt(-1);
    if (!data["active"].isArray() || sample.snoozed < 0 || list.size() + sample.snoozed > 64) return {};
    for (const auto &value : list) {
        const auto entry = value.toObject();
        const auto key = grouped ? entry["key"].toString() : value.toString();
        if (!digest.match(key).hasMatch() || sample.active.contains(key)) return {};
        if (grouped) {
            const auto session = entry["session"].toString();
            if (!digest.match(session).hasMatch()) return {};
            auto &group = sample.matches[session];
            if (group.keys.isEmpty()) group.oldest = sample.active.size() + 1;
            group.keys.insert(key);
        }
        sample.active.insert(key);
    }
    sample.verified = true;
    return sample;
}

void QuestionDelivery::receive(const QJsonObject &data, bool grouped)
{
    auto sample = DeliverySample::parse(data, owner, grouped, source);
    if (!sample.verified) {
        cancelSummary();
        verified = false;
        paused = true;
        emit sessions({}, false, true);
        status = sample.replaced ? "Gents identity changed. Stop checks and review the new Inbox before starting again." :
            "Checks paused · Active count unknown. Check Gents, the local desk and snoozes before retrying.";
        render();
        return;
    }
    const bool baseline = !verified;
    source = std::move(sample.source);
    auto &current = sample.active;
    verified = true;
    paused = false;
    status = QString("Checked %1 · Active: %2 · Snoozed: %3").arg(QTime::currentTime().toString("HH:mm:ss"))
        .arg(current.size()).arg(sample.snoozed);
    if (baseline || muted()) {
        cancelSummary();
    } else {
        pending.intersect(current);
        shown.intersect(current);
        for (const auto &key : std::as_const(current))
            if (!active.contains(key)) pending.insert(key);
    }
    active = std::move(current);
    emit sessions(sample.matches, grouped, true);
    next.start(30000);
    const int delay = policy["coalesceMs"].toInt(800);
    if (pending.isEmpty()) {
        group.stop();
        due = false;
    } else if (due || !delay) {
        return publish();
    } else if (!group.isActive()) {
        group.start(delay);
    }
    render();
}

void QuestionDelivery::publish()
{
    due = false;
    shown = std::exchange(pending, {});
    expire.stop();
    remaining = 8000;
    render();
    const auto &motion = scene->effectiveMotion();
    if (motion != "Still" && isVisible() && !window()->isMinimized())
        playRowAccent(pulse, motion == "Subtle");
    announce(this, QString("%1 newly active Gents questions. Review in question delivery.").arg(shown.size()));
}

void QuestionDelivery::render()
{
    if (shown.isEmpty()) settle();
    setVisible(!owner.isEmpty());
    setText(!verified ? (paused ? "Questions · Unknown" : "Questions · Checking…") :
        QString("Questions · %1").arg(active.size()) + (shown.isEmpty() ? QString() : QString(" · %1 new").arg(shown.size())));
    setToolTip(status + "\nReview the counted questions or stop checks in this window.");
    updateExpiry();
    emit changed();
}

void QuestionDelivery::inspect(QWidget *parent, const QJsonObject &instance, const LinkedPreview &preview)
{
    auto *dialog = new QDialog(parent);
    dialog->setWindowTitle("Question delivery · This window");
    dialog->setObjectName("questionDelivery");
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    auto *box = new QVBoxLayout(dialog);
    auto label = [&](const QString &text, const QString &name) {
        auto *line = new QLabel(text);
        line->setTextFormat(Qt::PlainText);
        line->setWordWrap(true);
        line->setObjectName(name);
        box->addWidget(line);
        return line;
    };
    label("Start checks local Gents question metadata every 30 seconds until you stop or close this window. "
          "No question text, answers, read marks or system notifications. The first count is silent.", "deliveryScope");
    auto *rules = label({}, "deliveryRules");
    auto *result = label({}, "deliveryStatus");
    auto *summary = new QHBoxLayout;
    auto *count = new QLabel;
    count->setObjectName("deliverySummary");
    count->setWordWrap(true);
    summary->addWidget(count, 1);
    auto *dismissSummary = new QPushButton("Dismiss summary");
    dismissSummary->setObjectName("deliveryDismiss");
    dismissSummary->setAutoDefault(false);
    dismissSummary->setToolTip("Hide the new count only. No question is answered or snoozed.");
    summary->addWidget(dismissSummary);
    box->addLayout(summary);
    auto *example = label({}, "deliveryExample");
    example->hide();
    auto *hideExample = new QTimer(dialog);
    hideExample->setSingleShot(true);
    connect(hideExample, &QTimer::timeout, example, &QWidget::hide);
    auto *bar = new QHBoxLayout;
    box->addLayout(bar);
    auto button = [&](const QString &text, const QString &name) {
        auto *item = new QPushButton(text);
        item->setObjectName(name);
        item->setAutoDefault(false);
        bar->addWidget(item);
        return item;
    };
    auto *start = button("Start", "deliveryStart");
    auto *stopChecks = button("Stop", "deliveryStop");
    auto *now = button("Check now", "deliveryCheck");
    auto *test = button("Test summary", "deliveryTest");
    connect(test, &QPushButton::clicked, dialog, [example, hideExample] {
        example->setText("Example only · 2 newly active Gents questions. No Inbox check.");
        example->show();
        announce(example, example->text());
        hideExample->start(8000);
    });
    auto *all = button("Review active…", "deliveryActive");
    auto *recent = button("Review new…", "deliveryNew");
    bar->addStretch();
    auto *close = button("Close", "deliveryClose");
    auto *activation = new ButtonActivation(dialog);
    activation->setParent(dialog);
    const auto update = [=, this] {
        activation->cancel();
        const auto hours = policy["quietHours"].toString();
        rules->setText(policy["grouped"].toBool() ?
            QString("Grouped summaries · %1 ms · %2. No summary while reviewing questions. Counts stay visible.")
                .arg(policy["coalesceMs"].toInt(800)).arg(hours.isEmpty() ? "No quiet hours" : "Quiet " + hours + " local time") :
            "Quiet badge only · Set navigation.alerts to grouped and include question in attention.notify for brief summaries.");
        result->setText((reader ? "Checking… " : "") + (owner.isEmpty() ? QString("Off · No background checks.") : status));
        start->setVisible(owner.isEmpty());
        stopChecks->setVisible(!owner.isEmpty());
        now->setEnabled(!owner.isEmpty() && !reader);
        all->setEnabled(verified && !reader && !active.isEmpty());
        recent->setEnabled(verified && !reader && !shown.isEmpty());
        count->setVisible(!shown.isEmpty());
        count->setText(QString("Newly active: %1 · Timer paused here. Dismissing keeps all questions active.").arg(shown.size()));
        dismissSummary->setVisible(!shown.isEmpty());
        dismissSummary->setEnabled(!reader);
    };
    connect(this, &QuestionDelivery::changed, dialog, update);
    activation->bind(start, [this, instance] { owner = instance; check(); });
    connect(stopChecks, &QPushButton::clicked, this, &QuestionDelivery::stop);
    activation->bind(now, [this] { check(); });
    activation->bind(dismissSummary, [this] { dismiss(); });
    activation->bind(all, [this, dialog, preview] { showCountedQuestions(dialog, owner, preview, "the active badge", active); });
    activation->bind(recent, [this, dialog, preview] { showCountedQuestions(dialog, owner, preview, "the latest summary", shown); });
    connect(close, &QPushButton::clicked, dialog, &QDialog::reject);
    update();
    dialog->resize(660, 230);
    close->setFocus();
    inspecting = true;
    updateExpiry();
    connect(dialog, &QDialog::finished, this, [this] {
        inspecting = false;
        updateExpiry();
    });
    dialog->open();
}

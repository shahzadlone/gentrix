#pragma once

#include "colors.h"
#include "fetch.h"
#include "list_activation.h"
#include "visible_message.h"

#include <QComboBox>
#include <QFormLayout>
#include <QHideEvent>
#include <QJsonArray>
#include <QLabel>
#include <QLineEdit>
#include <QPlainTextEdit>
#include <QRegularExpression>
#include <QSignalBlocker>
#include <QVBoxLayout>

// The desk owns the operation. Each visit borrows the Projects layer only
// for the two explicit handoffs; a process reply never invokes either one.
class ProjectClone final : public QDialog {
public:
    explicit ProjectClone(QWidget *desk) : QDialog(desk)
    {
        setObjectName("localClone");
        setWindowTitle("Clone locally · Projects");
        setWindowModality(Qt::ApplicationModal);
        setAttribute(Qt::WA_WindowPropagation);
        resize(800, 510);
        deskStyle(this, R"(
            QComboBox, QLineEdit, QPlainTextEdit { background: palette(base); border: 1px solid palette(mid);
                padding: 5px; selection-background-color: palette(highlight); selection-color: palette(highlighted-text); }
            QComboBox:focus, QLineEdit:focus, QPlainTextEdit:focus { border-color: palette(bright-text); }
            QPushButton#cloneApply:enabled { background: palette(alternate-base); color: palette(link); }
        )");
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(16, 14, 16, 14);
        auto *scope = new QLabel;
        scope->setTextFormat(Qt::PlainText);
        scope->setWordWrap(true);
        scope->setText("Create an independent local checkout of one branch and its committed history. Not a backup. "
                       "Excludes uncommitted changes, other branches and tags, external files and submodule contents. "
                       "Committed secrets may be included. No network, hooks, external filters or setup. Saving a project is separate.");
        box->addWidget(scope);
        auto *form = new QFormLayout;
        source->setObjectName("cloneSource");
        source->setAccessibleName("Saved local source project");
        source->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        source->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
        form->addRow("Saved project", source);
        destination->setObjectName("cloneDestination");
        destination->setAccessibleName("New local checkout directory");
        destination->setPlaceholderText("Absolute path to a new folder inside a local directory you own");
        auto *row = new QHBoxLayout;
        row->addWidget(destination, 1);
        row->addWidget(review);
        form->addRow("Destination", row);
        box->addLayout(form);
        details->setObjectName("cloneDetails");
        details->setAccessibleName("Reviewed source, branch, commit, destination and private staging directory");
        details->setReadOnly(true);
        details->setTabChangesFocus(true);
        box->addWidget(details, 1);
        state->setObjectName("cloneState");
        state->setTextFormat(Qt::PlainText);
        state->setWordWrap(true);
        state->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        box->addWidget(state);
        auto *bar = new QHBoxLayout;
        bar->addWidget(reset);
        bar->addWidget(inspect);
        bar->addWidget(background);
        bar->addStretch();
        bar->addWidget(closeButton);
        bar->addWidget(apply);
        bar->addWidget(offer);
        box->addLayout(bar);
        for (auto *button : {review, reset, inspect, background, closeButton, apply, offer}) {
            button->setAutoDefault(false);
            button->installEventFilter(this);
        }
        destination->installEventFilter(this);
        connect(destination, &QLineEdit::textChanged, this, &ProjectClone::invalidate);
        connect(source, &QComboBox::currentIndexChanged, this, &ProjectClone::invalidate);
        activation.bind(review, [this] { preview(); });
        activation.bind(apply, [this] { submit(true); });
        activation.bind(inspect, [this] { submit(false); });
        activation.bind(reset, [this] { startOver(false); });
        activation.bind(closeButton, [this] { reject(); });
        activation.bind(background, [this] {
            auto run = std::move(onBackground);
            if (leave()) run();
        });
        activation.bind(offer, [this] {
            auto run = std::move(onOffer);
            const auto data = std::exchange(projectReview, QJsonObject{});
            updateState(Finished, "Clone created. Check the outcome before reviewing this folder again.");
            if (leave()) run(data);
        });
    }

    void present(const QStringList &guard, const QJsonArray &projects, std::function<void()> background,
                 std::function<void(const QJsonObject &)> offer)
    {
        const bool changed = instance != guard;
        if (changed) {
            ++generation;
            instance = guard;
        }
        catalog = projects;
        onBackground = std::move(background);
        onOffer = std::move(offer);
        if (changed || editable()) startOver(!changed);
        else updateState(phase, state->text());
        show();
        if (editable()) destination->setFocus();
        else closeButton->setFocus();
    }

private:
    enum Phase { Editing, Reviewing, Ready, Applying, Inspecting, Uncertain, Finished };
    bool editable() const { return phase == Editing || phase == Reviewing || phase == Ready; }

    // Space and pointer presses use ButtonActivation. Return belongs only to
    // the focused button, never a default action that can change mid-stroke.
    class Gestures final : public ButtonActivation {
    public:
        using ButtonActivation::ButtonActivation;
        void cancel() override { owner = nullptr; ButtonActivation::cancel(); }
        bool filter(QPushButton *button, QEvent *event)
        {
            if (event->type() == QEvent::FocusOut) cancel();
            if (event->type() != QEvent::KeyPress && event->type() != QEvent::KeyRelease &&
                event->type() != QEvent::ShortcutOverride) return false;
            const auto &key = *static_cast<QKeyEvent *>(event);
            if (key.key() != Qt::Key_Return && key.key() != Qt::Key_Enter) return false;
            const bool plain = !(key.modifiers() & ~Qt::KeypadModifier) && !layoutCommit(key);
            if (event->type() == QEvent::KeyRelease && !key.isAutoRepeat()) {
                const bool commit = plain && owner == button && stroke == strokeId(key) && available(button);
                cancel();
                if (commit) button->click();
                return commit;
            }
            if (!plain) return false;
            event->accept();
            if (event->type() == QEvent::KeyPress && !key.isAutoRepeat()) {
                cancel();
                if (available(button)) owner = button;
                stroke = strokeId(key);
            }
            return true;
        }
    private:
        QPushButton *owner = nullptr;
        quint64 stroke = 0;
    } activation{this};

    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object == destination) {
            if (event->type() == QEvent::InputMethod) {
                composing = !static_cast<QInputMethodEvent *>(event)->preeditString().isEmpty();
                invalidate();
            } else if (composing && event->type() == QEvent::FocusOut) {
                composing = false;
                invalidate();
            }
        } else if (auto *button = qobject_cast<QPushButton *>(object)) {
            if (activation.filter(button, event)) return true;
        }
        return QDialog::eventFilter(object, event);
    }

    bool leave()
    {
        const auto visit = generation;
        QPointer<ProjectClone> self(this);
        hide();
        return self && !isVisible() && generation == visit;
    }

    void hideEvent(QHideEvent *event) override
    {
        onBackground = {};
        onOffer = {};
        background->setEnabled(false);
        offer->setEnabled(false);
        composing = false;
        invalidate();
        QDialog::hideEvent(event);
    }

    static QString label(const QString &value)
    {
        return visibleMessage(value).replace('\n', "\\n").replace('\t', "\\t");
    }

    void startOver(bool keepInput)
    {
        const QSignalBlocker blockSource(source), blockDestination(destination);
        const auto previous = keepInput ? source->currentData().toString() : QString();
        if (!keepInput) {
            composing = false;
            destination->setText({});
        }
        source->clear();
        for (const auto &value : std::as_const(catalog)) {
            const auto project = value.toObject();
            source->addItem(label(project["root"].toString()), project["id"].toString());
        }
        if (!previous.isEmpty()) source->setCurrentIndex(source->findData(previous));
        phase = Editing;
        invalidate();
    }

    void invalidate()
    {
        activation.cancel();
        if (!editable()) return;
        delete std::exchange(probe, nullptr);
        token.clear();
        input.clear();
        operation.clear();
        root.clear();
        projectReview = {};
        details->clear();
        updateState(Editing, source->count() ? "Choose a saved checkout and review the new destination. Nothing created yet."
                                             : "No available saved roots. Check Projects and refresh.");
    }

    void updateState(Phase next, const QString &message)
    {
        activation.cancel();
        phase = next;
        source->setEnabled(editable());
        destination->setEnabled(editable());
        review->setEnabled((phase == Editing || phase == Ready) && source->currentIndex() >= 0 && !composing &&
                           destination->text().startsWith('/') && !destination->text().contains(QChar::Null));
        apply->setEnabled(phase == Ready);
        background->setEnabled(phase == Applying && bool(onBackground));
        inspect->setEnabled(phase == Uncertain || phase == Finished);
        offer->setEnabled(phase == Finished && !projectReview.isEmpty() && bool(onOffer));
        reset->setEnabled(phase == Finished || phase == Editing || phase == Ready);
        state->setText(message);
    }

    void preview()
    {
        invalidate();
        updateState(Reviewing, "Checking the saved branch and destination on this machine…");
        probe = new QObject(this);
        const auto id = source->currentData().toString();
        const auto path = destination->text();
        fetch(probe, QStringList{"project-clone", "review", id, path} + instance, [this, id, path](const QJsonObject &reply) {
            std::exchange(probe, nullptr)->deleteLater();
            if (QApplication::activeModalWidget() != this) return invalidate();
            const auto request = reply["request"].toObject(), owner = request["instance"].toObject();
            const auto from = request["source"].toString(), stage = request["stage"].toString();
            const auto branch = request["branch"].toString(), commit = request["commit"].toString();
            static const QRegularExpression digest("\\Asha256:[0-9a-f]{64}\\z"), oid("\\A[0-9a-f]{40}(?:[0-9a-f]{24})?\\z"),
                identifier("\\A(?!0{32})[0-9a-f]{32}\\z");
            if (owner["boot"] != instance[1] || owner["keeper"] != instance[2] || request["project"] != id ||
                from != catalog.at(source->currentIndex()).toObject()["root"].toString() || request["root"] != path ||
                path != QDir::cleanPath(path) || !stage.startsWith('/') || stage == path || stage.contains(QChar::Null) ||
                !branch.startsWith("refs/heads/") || branch.size() == 11 || !oid.match(commit).hasMatch() ||
                !identifier.match(request["operation"].toString()).hasMatch() || !digest.match(reply["review"].toString()).hasMatch()) {
                const auto reason = reply["refused"].toString();
                updateState(Editing, reason == "conflict" ? "Destination in use. Choose a new folder. Nothing replaced."
                    : reason == "stale" ? "The original desk, project or checkout changed. Refresh Projects."
                    : reason == "unsupported" ? "Choose a supported local checkout on a branch with a commit."
                    : "Cannot verify the checkout or destination. Check the saved root, path and parent permissions.");
                return;
            }
            token = reply["review"].toString();
            operation = request["operation"].toString();
            root = path;
            input = QJsonDocument(request).toJson(QJsonDocument::Compact);
            details->setPlainText("Saved project: " + id + "\nSource: " + label(from) + "\nBranch: " + label(branch) +
                "\nCommit: " + commit + "\nNew checkout: " + label(root) + "\n\nOperation: " + operation +
                "\nPrivate staging folder (may remain after interruption):\n" + label(stage));
            updateState(Ready, "Review the exact commit and both paths. Clone locally creates a new directory without replacing files.");
        });
    }

    void submit(bool publish)
    {
        projectReview = {};
        updateState(publish ? Applying : Inspecting, publish
            ? "Cloning locally… Background returns to your terminal. Closing this dialog does not stop the clone."
            : "Checking this operation without running it again…");
        // A mutator outlives the Projects layer and the normal fetch deadline.
        // Discard even a late reply after a switch away and back to this desk.
        fetch(qApp, QStringList{"project-clone", publish ? "apply" : "inspect", token} + instance,
              [self = QPointer<ProjectClone>(this), visit = generation, publish](const QJsonObject &reply) {
                  if (self && self->generation == visit) self->outcome(reply, publish);
              }, input, FetchLifetime::Subscription);
    }

    void outcome(const QJsonObject &reply, bool publish)
    {
        const auto reason = reply["refused"].toString();
        if (publish && !reason.isEmpty() && reason != "unknown" && reason != "busy") {
            updateState(Finished, reason == "stale" ? "Clone refused. The original desk, source or destination changed. Review again."
                : reason == "conflict" ? "Clone refused. Destination in use. Nothing replaced."
                : "Clone refused. Check the checkout, destination, permissions and free space.");
            return;
        }
        const auto result = reply["operation"] == operation && reply["root"] == root ? reply["state"].toString() : QString();
        if (result == "published") {
            const auto data = reply["projectReview"].toObject();
            static const QRegularExpression digest("\\A[0-9a-f]{64}\\z");
            if (data["source"] == root && data["root"] == root && data["name"] == root.section('/', -1) &&
                data["existing"].isNull() && digest.match(data["review"].toString()).hasMatch()) projectReview = data;
            updateState(Finished, projectReview.isEmpty() ? "Clone created. No verified new project to review. Check Projects."
                : "Clone created. Review as project to decide whether to save it. Nothing launched.");
        } else if (result == "failed") {
            updateState(Finished, "Clone failed. Check the destination and private staging folder before starting over.");
        } else if (result == "changed" || result == "missing") {
            updateState(Finished, result == "changed" ? "Checkout changed. Check the destination before starting over."
                : "Checkout missing. Check the destination and private staging folder before starting over.");
        } else {
            updateState(Uncertain, "Clone outcome unknown. Check this exact operation again. Do not repeat the clone.");
        }
    }

    static QPushButton *button(const QString &name, const QString &text)
    {
        auto *action = new QPushButton(text);
        action->setObjectName(name);
        return action;
    }

    QComboBox *source = new QComboBox;
    QLineEdit *destination = new QLineEdit;
    QPlainTextEdit *details = new QPlainTextEdit;
    QLabel *state = new QLabel;
    QPushButton *review = button("cloneReview", "Review clone"), *apply = button("cloneApply", "Clone locally"),
                *background = button("cloneBackground", "Background"), *inspect = button("cloneInspect", "Check outcome"),
                *offer = button("cloneOffer", "Review as project…"), *reset = button("cloneReset", "Start over"),
                *closeButton = button("cloneClose", "Close");
    Phase phase = Editing;
    bool composing = false;
    QObject *probe = nullptr;
    quint64 generation = 0;
    QStringList instance;
    QJsonArray catalog;
    QString token, operation, root;
    QByteArray input;
    QJsonObject projectReview;
    std::function<void()> onBackground;
    std::function<void(const QJsonObject &)> onOffer;
};

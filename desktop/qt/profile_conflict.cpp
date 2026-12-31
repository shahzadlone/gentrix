#include "colors.h"
#include "profile_conflict.h"
#include "profile.h"
#include "list_activation.h"
#include "visible_message.h"

#include <QByteArrayView>
#include <QDialog>
#include <QFontDatabase>
#include <QGridLayout>
#include <QJsonArray>
#include <QJsonObject>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QShortcut>
#include <QVBoxLayout>
#include <utility>

namespace {
using Stage = std::function<void(const QByteArray &)>;

enum class Side { Neither, Draft, Disk };

struct Region {
    int start, end, line;
    QByteArray draft, disk;
    const char *origin;
    Side side;

    const QByteArray &chosen() const { return side == Side::Disk ? disk : draft; }
};

QPushButton *button(const QString &id, const QString &text)
{
    auto *b = new QPushButton(text);
    b->setObjectName(id);
    b->setAccessibleName(text);
    b->setAutoDefault(false);
    return b;
}

QLabel *label(const QString &id)
{
    auto *l = new QLabel;
    l->setObjectName(id);
    l->setTextFormat(Qt::PlainText);
    l->setWordWrap(true);
    l->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
    return l;
}

QString describe(QByteArrayView bytes)
{
    QString text = QString("%1 bytes").arg(bytes.size());
    if (bytes.isEmpty())
        return text;
    if (bytes.startsWith("\xef\xbb\xbf"))
        text += " · UTF-8 BOM";
    int lf = 0, crlf = 0, cr = 0;
    for (qsizetype i = 0; i < bytes.size(); ++i) {
        if (bytes[i] == '\n')
            ++lf;
        else if (bytes[i] == '\r') {
            if (i + 1 < bytes.size() && bytes[i + 1] == '\n') {
                ++crlf;
                ++i;
            } else {
                ++cr;
            }
        }
    }
    if (crlf)
        text += QString(" · %1 CRLF").arg(crlf);
    if (lf)
        text += QString(" · %1 LF").arg(lf);
    if (cr)
        text += QString(" · %1 CR").arg(cr);
    if (!bytes.endsWith('\n') && !bytes.endsWith('\r'))
        text += " · no final newline";
    return text;
}

struct Column {
    QLabel *detail = label("conflictDetail");
    QPlainTextEdit *editor = new QPlainTextEdit;

    void add(QGridLayout *grid, int column, const QString &id, const QString &title)
    {
        editor->setObjectName(id);
        editor->setAccessibleName(title);
        editor->setReadOnly(true);
        editor->setTabChangesFocus(true);
        editor->setLineWrapMode(QPlainTextEdit::NoWrap);
        editor->setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
        grid->setColumnStretch(column, 1);
        grid->addWidget(new QLabel(title), 0, column);
        grid->addWidget(detail, 1, column);
        grid->addWidget(editor, 2, column);
    }

    void show(QByteArrayView bytes, const QString &action = {})
    {
        detail->setText(action + describe(bytes));
        editor->setAccessibleDescription(detail->text());
        editor->setPlainText(QString::fromUtf8(bytes));
    }
};

// Check the client's byte ranges against both snapshots before offering to stage.
bool consume(QByteArrayView &source, QByteArrayView prefix)
{
    if (!source.startsWith(prefix))
        return false;
    source = source.sliced(prefix.size());
    return true;
}

class ProfileConflict final : public QDialog {
public:
    ProfileConflict(QDialog *parent, const QJsonObject &current, const QByteArray &draft,
                    const QJsonObject &comparison, Stage stage)
        : QDialog(parent), original(current["source"].toString().toUtf8())
    {
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("profileConflict");
        setAttribute(Qt::WA_DeleteOnClose);
        setWindowTitle("Settings · Compare profile");
        resize(1060, 580);
        deskStyle(this, R"(
            QLabel#conflictSummary { font-weight: 600; }
            QLabel#conflictDetail { color: palette(light); }
            QPlainTextEdit { background: palette(base); border: 1px solid palette(mid); padding: 5px;
                selection-background-color: palette(highlight); selection-color: palette(highlighted-text); }
            QPlainTextEdit:focus { border-color: palette(bright-text); }
            QPushButton:checked, QPushButton#stageResolution:enabled { background: palette(alternate-base); color: palette(link); }
        )");
        auto *box = new QVBoxLayout(this);
        box->setContentsMargins(16, 14, 16, 14);
        box->addWidget(summary);
        auto *nav = new QHBoxLayout;
        nav->addWidget(position, 1);
        nav->addWidget(previous);
        nav->addWidget(next);
        nav->addWidget(previousConflict);
        nav->addWidget(nextConflict);
        box->addLayout(nav);
        auto *grid = new QGridLayout;
        const bool fallback = !current["warning"].toString().isEmpty();
        const QString origin = fallback ? "Last approved" : "Original";
        baseColumn.add(grid, 0, "conflictOriginal", origin);
        draftColumn.add(grid, 1, "conflictDraft", "Draft");
        diskColumn.add(grid, 2, "conflictDisk", "On disk");
        chooseDraft->setCheckable(true);
        chooseDisk->setCheckable(true);
        grid->addWidget(chooseDraft, 3, 1);
        grid->addWidget(chooseDisk, 3, 2);
        box->addLayout(grid, 1);
        auto *footer = new QHBoxLayout;
        auto *help = label("conflictHelp");
        help->setText("Review replaces the draft only. Apply in Settings writes the profile. Cancel keeps your draft.");
        footer->addWidget(help, 1);
        auto *cancel = button("cancelResolution", "Cancel");
        cancel->setDefault(true);
        footer->addWidget(cancel);
        footer->addWidget(review);
        box->addLayout(footer);

        const auto from = current["path"].toString();
        const auto to = comparison["path"].toString();
        const bool wasPresent = current["present"].toBool();
        const bool present = comparison["present"].toBool();
        paths = origin + " · " + visibleMessage(from);
        if (!wasPresent)
            paths += " · Missing file, showing built-in template";
        paths += "\nOn disk · " + visibleMessage(to);
        if (!present)
            paths += wasPresent && from == to ? " · File removed, showing built-in template" :
                                               " · Missing file, showing built-in template";
        else if (!wasPresent && from == to)
            paths += " · File created outside Settings";
        if (from != to)
            paths += "\nProfile path changed. Review accepts the new path for this draft.";

        const auto disk = comparison["source"].toString().toUtf8();
        if (original.size() > ProfileDraft::maxBytes || draft.size() > ProfileDraft::maxBytes ||
            disk.size() > ProfileDraft::maxBytes) {
            error = "Profile exceeds 256 KiB. Draft unchanged.";
        } else if (!comparison["regions"].isArray() || !load(comparison["regions"].toArray(), draft, disk)) {
            error = "Incomplete profile comparison. Draft unchanged.";
            regions.clear();
        } else if (!comparison["error"].isNull()) {
            error = "Invalid profile on disk · " + visibleMessage(comparison["error"].toString());
            help->setText("Comparison only. Repair the file outside Settings, then compare again. Your draft is retained.");
        }
        if (regions.isEmpty()) {
            baseColumn.show(original);
            draftColumn.show(draft);
            diskColumn.show(disk);
            chooseDraft->setEnabled(false);
            chooseDisk->setEnabled(false);
            position->setText(error.isEmpty() ? "No text changes. Review accepts the current target and keeps the draft intact." :
                                                "Comparison only · Review unavailable");
        }
        approval.bind(previous, [this] { showRegion(index - 1); });
        approval.bind(next, [this] { showRegion(index + 1); });
        const auto bindConflict = [this](QPushButton *button, int direction, QKeySequence sequence) {
            button->setToolTip("Skip resolved changes and wrap around · " + sequence.toString(QKeySequence::NativeText));
            button->setAccessibleDescription(button->toolTip());
            auto *key = new QShortcut(sequence, this, button, &QPushButton::click);
            key->setAutoRepeat(false);
            approval.bind(button, [this, direction] {
                const int count = regions.size();
                int at = index;
                do {
                    at = (at + direction + count) % count;
                } while (regions.at(at).side != Side::Neither);
                if (at != index) showRegion(at);
            });
        };
        bindConflict(previousConflict, -1, QKeySequence(Qt::SHIFT | Qt::Key_F3));
        bindConflict(nextConflict, 1, QKeySequence(Qt::Key_F3));
        approval.bind(chooseDraft, [this] { choose(Side::Draft); });
        approval.bind(chooseDisk, [this] { choose(Side::Disk); });
        // Qt toggles checkable buttons before clicked(), even if a held
        // choice was cancelled. Paint only the region's committed choice.
        for (auto *button : {chooseDraft, chooseDisk})
            connect(button, &QPushButton::clicked, this, &ProfileConflict::updateChoice);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        approval.bind(review, [this, owner = QPointer<QDialog>(parent), stage = std::move(stage)] {
            const auto bytes = compose();
            if (acceptLayer(this, owner->isModal() ? owner.data() : nullptr) && owner && owner->isVisible())
                stage(bytes);
        });
        showRegion(0);
        cancel->setFocus();
    }

private:
    bool load(const QJsonArray &changes, QByteArrayView draft, QByteArrayView disk)
    {
        regions.reserve(changes.size());
        int offset = 0;
        for (const auto &item : changes) {
            const auto data = item.toObject();
            const auto start = data["start"].toInt(-1);
            const auto end = data["end"].toInt(-1);
            if (start < offset || end < start || end > original.size())
                return false;
            const auto gap = QByteArrayView(original).sliced(offset, start - offset);
            Region r{start, end, data["line"].toInt(), data["draft"].toString().toUtf8(),
                     data["disk"].toString().toUtf8(), nullptr, Side::Neither};
            if (!consume(draft, gap) || !consume(disk, gap) || !consume(draft, r.draft) || !consume(disk, r.disk))
                return false;
            const auto kind = data["kind"].toString();
            if (kind == "draft") {
                r.origin = "Draft only";
                r.side = Side::Draft;
            } else if (kind == "disk") {
                r.origin = "On disk only";
                r.side = Side::Disk;
            } else if (kind == "same") {
                r.origin = "Same change on both sides";
                r.side = Side::Draft;
            } else if (kind == "conflict") {
                r.origin = "Conflict";
                ++unresolved;
            } else {
                return false;
            }
            size += r.chosen().size() - (end - start);
            regions.append(std::move(r));
            offset = end;
        }
        const auto tail = QByteArrayView(original).sliced(offset);
        return draft == tail && disk == tail;
    }

    void showRegion(int number)
    {
        index = number;
        previous->setEnabled(index > 0);
        next->setEnabled(index + 1 < regions.size());
        if (!regions.isEmpty()) {
            const auto &r = regions.at(index);
            const bool insert = r.start == r.end;
            baseColumn.show(QByteArrayView(original).sliced(r.start, r.end - r.start), insert ? "Insertion point · " : "");
            const auto action = [insert](const QByteArray &part) {
                if (insert)
                    return part.isEmpty() ? "No insertion · " : "Inserted · ";
                return part.isEmpty() ? "Deleted · " : "";
            };
            draftColumn.show(r.draft, action(r.draft));
            diskColumn.show(r.disk, action(r.disk));
        }
        updateChoice();
    }

    void choose(Side side)
    {
        auto &r = regions[index];
        if (r.side == Side::Neither)
            --unresolved;
        size -= r.chosen().size();
        r.side = side;
        size += r.chosen().size();
    }

    void updateChoice()
    {
        approval.cancel();
        previousConflict->setEnabled(unresolved != 0);
        nextConflict->setEnabled(unresolved != 0);
        if (!regions.isEmpty()) {
            const auto &r = regions.at(index);
            chooseDraft->setChecked(r.side == Side::Draft);
            chooseDisk->setChecked(r.side == Side::Disk);
            const auto choice = r.side == Side::Draft ? "Using draft" : r.side == Side::Disk ? "Using disk" : "Choose a side";
            position->setText(QString("Change %1 of %2 · Original line %3 · %4 · %5")
                              .arg(index + 1).arg(regions.size()).arg(r.line).arg(r.origin, choice));
        }
        QString status = error;
        if (status.isEmpty()) {
            if (unresolved)
                status = QString("%1 unresolved · Choose Draft or On disk for each conflict.").arg(unresolved);
            else if (size > ProfileDraft::maxBytes)
                status = "Resolution exceeds 256 KiB. Change your selections to review.";
        }
        review->setEnabled(status.isEmpty());
        if (status.isEmpty())
            status = QString("Resolved draft · %1 bytes · Ready for review").arg(size);
        summary->setText(paths + '\n' + status);
    }

    QByteArray compose() const
    {
        // Text widgets normalize line endings. Only splice the original UTF-8 snapshots.
        if (regions.isEmpty())
            return original;
        QByteArray bytes;
        bytes.reserve(size);
        int offset = 0;
        for (const auto &r : regions) {
            bytes.append(original.constData() + offset, r.start - offset);
            bytes.append(r.chosen());
            offset = r.end;
        }
        bytes.append(original.constData() + offset, original.size() - offset);
        return bytes;
    }

    ButtonActivation approval{this};
    const QByteArray original;
    QList<Region> regions;
    qsizetype size = original.size();
    int index = 0, unresolved = 0;
    QString paths, error;
    Column baseColumn, draftColumn, diskColumn;
    QLabel *summary = label("conflictSummary"), *position = label("conflictRegion");
    QPushButton *previous = button("conflictPrevious", "Previous change");
    QPushButton *next = button("conflictNext", "Next change");
    QPushButton *previousConflict = button("previousUnresolved", "Previous conflict");
    QPushButton *nextConflict = button("nextUnresolved", "Next conflict");
    QPushButton *chooseDraft = button("chooseDraft", "Use draft");
    QPushButton *chooseDisk = button("chooseDisk", "Use disk");
    QPushButton *review = button("stageResolution", "Review resolution");
};
} // namespace

void compareProfile(QDialog *parent, const QJsonObject &current, const QByteArray &draft,
                    const QJsonObject &comparison, Stage stage)
{
    (new ProfileConflict(parent, current, draft, comparison, std::move(stage)))->open();
}

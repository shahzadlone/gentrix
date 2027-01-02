#include "private_archive.h"
#include "kept_files.h"
#include "private_hex.h"
#include "visible_choice.h"
#include "visible_message.h"

#include <QComboBox>
#include <QHeaderView>
#include <QPlainTextEdit>
#include <QSignalBlocker>
#include <QStackedWidget>
#include <QStringDecoder>
#include <QVBoxLayout>

namespace {
QString refusal(const QJsonObject &reply)
{
    const auto reason = reply["refused"];
    if (reason == "stale") return "File or root changed. The earlier listing is not live. Refresh Files to read a new version.";
    if (reason == "unsupported") return "Unsupported or damaged archive or member. No partial result shown.";
    if (reason == "exhausted") return "An archive limit was exceeded. No partial result shown.";
    if (reason == "denied") return "Cannot read this entry. Check permissions and entry type.";
    return "Cannot verify this version and entry. Refresh Files before trying again.";
}

// A return to a parent level never reads the archive again. Its stored
// listing and selection are only evidence for the version in file.selection.
struct Level {
    QString format, path;
    QJsonArray entries;
    int current = -1, scroll = 0;
};

class Archive final : public QDialog {
public:
    Archive(QDialog *parent, const PrivateFileView &file) : QDialog(parent), file(file)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("privateArchive");
        setWindowTitle("Archive · Private snapshot");
        resize(830, 585);
        auto *layout = new QVBoxLayout(this);
        auto *origin = new QLabel(file.origin);
        status->setObjectName("archiveStatus");
        version->setObjectName("archiveVersion");
        for (auto *label : {origin, version, status}) {
            label->setTextFormat(Qt::PlainText);
            label->setWordWrap(true);
            layout->addWidget(label);
        }
        version->hide();
        rows->setObjectName("archiveEntries");
        rows->setAccessibleName("Archive entries in source order. Select an entry, then choose an action.");
        rows->setHeaderLabels({"Entry", "Member name", "Type", "Bytes"});
        rows->setRootIsDecorated(false);
        rows->setUniformRowHeights(true);
        rows->setTextElideMode(Qt::ElideMiddle);
        rows->setSelectionMode(QAbstractItemView::SingleSelection);
        rows->header()->setStretchLastSection(false);
        rows->header()->setSectionResizeMode(1, QHeaderView::Stretch);
        rows->setColumnWidth(0, 65);
        rows->setColumnWidth(2, 105);
        rows->setColumnWidth(3, 115);
        pages->addWidget(rows);
        layout->addWidget(pages, 1);
        detail->setObjectName("archiveSelection");
        detail->setAccessibleName("Archive location and source entry");
        detail->setReadOnly(true);
        detail->setTabChangesFocus(true);
        detail->setFixedHeight(4 * detail->fontMetrics().lineSpacing() + 12);
        layout->addWidget(detail);
        guide->setObjectName("archiveGuide");
        guide->setTextFormat(Qt::PlainText);
        guide->setWordWrap(true);
        layout->addWidget(guide);
        auto *bar = new QHBoxLayout;
        back->setObjectName("archiveBack");
        preview->setObjectName("readArchiveMember");
        nested->setObjectName("browseNested");
        keep->setObjectName("keepArchive");
        format->setObjectName("archiveDisplay");
        format->setAccessibleName("Member display");
        format->addItems({"Text", "Hex"});
        auto *close = new QPushButton("Close");
        for (auto *button : {back, preview, nested, keep, close}) button->setAutoDefault(false);
        bar->addWidget(back);
        bar->addWidget(format);
        bar->addWidget(preview);
        bar->addWidget(nested);
        bar->addStretch();
        bar->addWidget(keep);
        bar->addWidget(close);
        layout->addLayout(bar);
        keep->hide();
        format->hide();
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(rows, &QTreeWidget::itemSelectionChanged, this, [this] { selection(); });
        connect(rows, &QTreeWidget::currentItemChanged, this, [this] { selection(); });
        choice.bind(preview, guide, [this] { read(true); });
        choice.bind(nested, guide, [this] { read(false); });
        connect(back, &QPushButton::clicked, this, [this] {
            if (pages->currentWidget() != rows) {
                pages->setCurrentWidget(rows);
                while (pages->count() > 1) delete pages->widget(1);
                member.clear();
                format->hide();
                preview->show();
                nested->show();
                selection();
                describe();
            } else {
                levels.removeLast();
                display();
            }
            rows->setFocus();
        });
        connect(format, &QComboBox::currentIndexChanged, this, [this] { displayMember(); });
        open();
        read(false);
    }

private:
    void selection()
    {
        activation.cancel();
        preview->setEnabled(false);
        nested->setEnabled(false);
        back->setEnabled(!busy && (levels.size() > 1 || pages->currentWidget() != rows));
        guide->setText("ZIP, tar or gzip tar · Up to 512 entries per level. Nested archives: two levels, 2 MiB per member. Preview: 64 KiB. Nothing extracted to disk.");
        auto *row = rows->currentItem();
        if (!row || !row->isSelected()) {
            detail->clear();
            return;
        }
        const auto &level = levels.constLast();
        detail->setPlainText(level.path + "#" + row->text(0) + " · " + row->text(1));
        if (row->text(2) != "file") {
            guide->setText("Listing only. Links, directories, special entries and unsafe paths cannot be opened.");
            return;
        }
        const auto size = row->text(3).toULongLong();
        preview->setEnabled(!busy && size <= 65536);
        nested->setEnabled(!busy && size <= (2 << 20) && levels.size() < 3);
    }

    void describe()
    {
        const auto &level = levels.constLast();
        status->setText(QString("%1 · %2 entries · Level %3 of 3 · Listed sizes, not verified contents")
                        .arg(level.format).arg(level.entries.size()).arg(levels.size()));
    }

    void display()
    {
        const auto &level = levels.constLast();
        const QSignalBlocker block(rows);
        rows->clear();
        int number = 0;
        for (const auto &value : level.entries) {
            const auto entry = value.toObject();
            const auto name = visibleMessage(entry["name"].toObject()["display"].toString());
            new QTreeWidgetItem(rows, {QString::number(++number), name, entry["kind"].toString(), entry["size"].toString()});
        }
        // Enter the list with a real selected row. Qt can focus the first
        // index without selecting it, leaving Home with nowhere to move.
        if (number) {
            rows->setCurrentItem(rows->topLevelItem(qMax(0, level.current)), 0,
                                 QItemSelectionModel::ClearAndSelect | QItemSelectionModel::Rows);
            rows->verticalScrollBar()->setValue(level.scroll);
        }
        describe();
        selection();
        rows->setFocus();
    }

    void displayMember()
    {
        if (format->currentIndex() == 1) {
            if (pages->count() == 2) pages->addWidget(new PrivateHex(member));
            pages->setCurrentIndex(2);
            guide->setText(PrivateHex::description());
        } else {
            pages->setCurrentIndex(1);
            guide->setText("Read-only text · Controls and direction marks shown as code points. No markup, links or commands run.");
        }
        pages->currentWidget()->setFocus();
    }

    void showMember(QByteArray bytes)
    {
        member = std::move(bytes);
        QStringDecoder utf8(QStringDecoder::Utf8, QStringDecoder::Flag::Stateless | QStringDecoder::Flag::ConvertInitialBom);
        const QString text = utf8(member);
        const bool plain = !utf8.hasError() && !member.contains('\0');
        auto *body = new PrivateDocument;
        body->setObjectName("archiveText");
        body->setAccessibleName("Private archive member text");
        if (plain) body->setPlainText(visibleMessage(text));
        pages->addWidget(body);
        preview->hide();
        nested->hide();
        back->setEnabled(true);
        status->setText(QString("Complete member · %1 bytes · %2").arg(member.size()).arg(plain ? "UTF-8" : "Binary or not UTF-8"));
        const QSignalBlocker block(format);
        format->setCurrentIndex(plain ? 0 : 1);
        format->setVisible(plain);
        displayMember();
    }

    void read(bool asMember)
    {
        QJsonArray route;
        QString path;
        if (!levels.isEmpty()) {
            auto &level = levels.last();
            level.current = rows->indexOfTopLevelItem(rows->currentItem());
            level.scroll = rows->verticalScrollBar()->value();
            path = detail->toPlainText() + '\n';
            for (const auto &ancestor : std::as_const(levels)) route.append(ancestor.current + 1);
        }
        busy = true;
        selection();
        rows->setEnabled(false);
        status->setText(asMember ? "Checking this version and reading one member…" : "Checking this version and reading the directory…");
        QStringList command{"files-read", file.project, asMember ? "--archive-member" : "--archive"};
        for (const auto &index : route) command.append(QString::number(index.toInt()));
        fetch(this, command + file.guard, [this, route, path, asMember](const QJsonObject &data) {
            busy = false;
            rows->setEnabled(true);
            selection();
            if (!levels.isEmpty() && (rows->indexOfTopLevelItem(rows->currentItem()) != levels.constLast().current ||
                                      !rows->currentItem()->isSelected())) {
                status->setText("Selection changed. Choose the intended member again.");
                return;
            }
            if (data["project"] == file.project && data["selection"] == file.selection && data["route"] == route) {
                if (asMember && data["bytes"].isString() && data["size"] == rows->currentItem()->text(3)) {
                    auto bytes = QByteArray::fromBase64(data["bytes"].toString().toLatin1(), QByteArray::AbortOnBase64DecodingErrors);
                    if (bytes.size() == data["size"].toString().toLongLong() && bytes.size() <= 65536) {
                        showMember(std::move(bytes));
                        return;
                    }
                } else if (!asMember && data["kind"].isString() && data["entries"].isArray()) {
                    levels.append(Level{data["kind"].toString().toUpper(), path, data["entries"].toArray()});
                    display();
                    if (file.kept && levels.size() == 1)
                        file.kept->offerProjection(this, keep, version, file, levels.first().format);
                    announce(status, status->text());
                    return;
                }
            }
            status->setText(refusal(data));
            announce(status, status->text());
        }, QJsonDocument(file.selection).toJson(QJsonDocument::Compact));
    }

    PrivateFileView file;
    QList<Level> levels;
    QByteArray member;
    bool busy = false;
    QTreeWidget *rows = new QTreeWidget;
    QStackedWidget *pages = new QStackedWidget;
    QPlainTextEdit *detail = new QPlainTextEdit;
    QLabel *version = new QLabel("Private archive"), *status = new QLabel, *guide = new QLabel;
    QComboBox *format = new QComboBox;
    QPushButton *preview = new QPushButton("Read member"), *nested = new QPushButton("Browse nested…");
    QPushButton *back = new QPushButton("Back"), *keep = new QPushButton;
    ButtonActivation activation{this};
    VisibleChoice choice{rows, activation};
};
} // namespace

void openPrivateArchive(QDialog *parent, const PrivateFileView &file)
{
    new Archive(parent, file);
}

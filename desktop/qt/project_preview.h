#pragma once

#include "fetch.h"
#include "kept_files.h"
#include "private_archive.h"
#include "private_hex.h"
#include "private_json.h"
#include "private_markdown.h"
#include "private_photo.h"
#include "private_table.h"
#include "preview_find.h"
#include "visible_message.h"

#include <QComboBox>
#include <QHBoxLayout>
#include <QSignalBlocker>
#include <QStackedWidget>
#include <QDialog>
#include <QJsonDocument>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPointer>
#include <QPushButton>
#include <QVBoxLayout>
#include <optional>

class ProjectPreview final : public QDialog {
public:
    enum Source { Stored, Working, File };
    enum Display { Raw, Markdown, Json, Hex };
    struct Snapshot {
        QString status;
        std::optional<QString> text;
        QString identity, digest;
        int binarySize = 0;
        int largeSize = 0;
    };

    static Snapshot decode(const QJsonObject &data, const QString &id, const QString &pin,
                           const QJsonObject &selection, Source type, const QString &mode = {})
    {
        const bool working = type != Stored;
        if (data["project"] != id || (type != File && data["pin"] != pin) || data["selection"] != selection ||
            (!working && data["mode"] != mode) || !data["size"].isString()) {
            const bool stale = data["refused"] == "stale";
            if (type == File)
                return {stale ? "File or root changed. Refresh Files and select the intended version."
                              : "Cannot read this file. Check permissions and refresh Files.", {}};
            if (working)
                return {stale ? "The working file, checkout or index changed. Reopen Working files and select the intended version."
                              : "Cannot verify this working file. Check file permissions and reopen Working files.", {}};
            return {stale ? "The checkout or index changed. Reopen the comparison and select the intended version."
                          : "Cannot verify the selected object. Check the index and reopen the comparison.", {}};
        }
        const auto size = data["size"].toString() + " bytes · ";
        if (data["kind"] == "binary")
            return {size + "Binary or not UTF-8. No text preview.", {}, {}, {}, data["size"].toString().toInt()};
        if (data["kind"] == "too_large") {
            const int bytes = data["size"].toString().toInt();
            if (type == File && bytes > 65536 && bytes <= (8 << 20))
                return {size + "Over the 64 KiB text limit. Choose a format for a separate read.", {}, {}, {}, 0, bytes};
            return {size + (type == File ? "Over the 8 MiB format and 64 KiB text limits. No partial preview." :
                                          "Over the 64 KiB limit. No partial preview."), {}};
        }
        if (data["kind"] != "text" || !data["content"].isString()) return {"Could not verify the selected text.", {}};
        return {size + (working ? "Working file · UTF-8 text" : mode == "120000" ? "Symbolic link target text only" : "Stored UTF-8 text"),
                data["content"].toString(), data["identity"].toString(), data["digest"].toString()};
    }

    ProjectPreview(QWidget *parent, const QStringList &guard, const QString &id, const QString &pin,
                   const QString &source, const QJsonObject &selection, Source type, const QString &mode = {},
                   KeptFiles *kept = nullptr, const Snapshot *verified = nullptr,
                   Display initial = Raw, int byteSize = 0, const FileBrowseScope &scope = {}) : QDialog(parent)
    {
        const bool working = type != Stored;
        const bool file = type == File;
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName(file ? "filePreview" : working ? "workingPreview" : "stagedPreview");
        setWindowTitle(file ? "Files · Private preview" : working ? "Projects · Private working file" : "Projects · Private Git object");
        resize(820, 535);
        auto *box = new QVBoxLayout(this);
        auto *origin = new QLabel(source + (working ? "\nVersion: " + selection["version"].toString() : "\nObject: " + selection["oid"].toString()));
        auto *state = new QLabel(file ? "Checking the saved root and file version…" : working ? "Checking the selected working file and index…" : "Checking the selected object and index…");
        state->setObjectName(file ? "filePreviewState" : working ? "workingPreviewState" : "stagedPreviewState");
        for (auto *label : {origin, state}) {
            label->setTextFormat(Qt::PlainText);
            label->setWordWrap(true);
            label->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
            box->addWidget(label);
        }
        auto *body = new QPlainTextEdit;
        body->setAccessibleName(working ? "Private working file, plain text only" : "Private Git object, plain text only");
        body->setObjectName(file ? "fileText" : working ? "workingText" : "stagedText");
        body->setReadOnly(true);
        body->setTabChangesFocus(true);
        auto *pages = new QStackedWidget;
        pages->addWidget(body);
        auto *find = new QPushButton("Find…");
        find->setObjectName("previewFind");
        find->setToolTip("Find in displayed text · Ctrl+F");
        find->setAutoDefault(false);
        auto *search = new PreviewFind(body, find);
        connect(pages, &QStackedWidget::currentChanged, search, [pages, search] {
            search->setPage(pages->currentWidget());
        });
        box->addWidget(search);
        box->addWidget(pages, 1);
        auto *note = new QLabel(working
            ? "Read-only working file snapshot, not a stored Git version. Controls and direction marks are shown as code points. Links are not followed."
            : "Read-only Git snapshot, not the working file. Controls and direction marks are shown as code points. Links are not followed.");
        note->setObjectName("previewNote");
        note->setWordWrap(true);
        // A one-line hint must not enlarge a newly shown page and clamp
        // its saved scroll position before the new hint is laid out.
        note->setMinimumHeight(2 * note->fontMetrics().lineSpacing());
        box->addWidget(note);
        auto *bar = new QHBoxLayout;
        auto *format = new QComboBox;
        format->setObjectName("previewFormat");
        format->setAccessibleName("Private snapshot display");
        format->addItems({"Raw text", "Markdown", "JSON", "Hex"});
        format->hide();
        bar->addWidget(format);
        bar->addWidget(find);
        QPushButton *compare = nullptr;
        QPushButton *keep = nullptr;
        if (kept) {
            compare = new QPushButton("Compare with disk…");
            compare->setAutoDefault(false);
            compare->setObjectName("compareKept");
            compare->hide();
            compare->installEventFilter(search);
            bar->addWidget(compare);
            keep = new QPushButton;
            keep->setAutoDefault(false);
            keep->setObjectName("keepFile");
            keep->hide();
            keep->installEventFilter(search);
            bar->addWidget(keep);
        }
        bar->addStretch();
        auto *close = new QPushButton("Close");
        for (QWidget *control : QList<QWidget *>{this, origin, state, format, find, close})
            control->installEventFilter(search);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        bar->addWidget(close);
        box->addLayout(bar);
        const auto readHex = [=, this](int size, QPushButton *bytes) {
            if (bytes) bytes->setEnabled(false);
            state->setText("Checking the selected version and reading private bytes…");
            fetch(this, QStringList{"files-read", id, "--bytes"} + guard, [=, this](const QJsonObject &data) {
                if (data["project"] != id || data["selection"] != selection || data["size"] != QString::number(size) || !data["bytes"].isString()) {
                    state->setText(data["refused"] == "stale" ? "File or root changed. Refresh Files and select the intended version." :
                                   "Cannot verify the selected file. Refresh Files before trying again.");
                    return;
                }
                const auto raw = QByteArray::fromBase64(data["bytes"].toString().toLatin1(), QByteArray::AbortOnBase64DecodingErrors);
                if (raw.size() != size) {
                    state->setText("Cannot verify the complete file. No partial preview.");
                    return;
                }
                auto *hex = new PrivateHex(raw);
                pages->addWidget(hex);
                pages->setCurrentWidget(hex);
                if (bytes) bytes->hide();
                state->setText(QString("%1 bytes · Working file · Hex").arg(size));
                if (kept) kept->offerProjection(this, keep, state,
                                                 {source, origin->text(), guard, id, selection, kept, scope}, "Hex");
                note->setText(PrivateHex::description());
                find->setEnabled(!raw.isEmpty());
                hex->setFocus();
            }, QJsonDocument(selection).toJson(QJsonDocument::Compact));
        };
        const auto present = [=, this](const Snapshot &snapshot) {
            state->setText(snapshot.status);
            if (file && (snapshot.largeSize || snapshot.binarySize > 0)) {
                auto *archive = new QPushButton("Read archive…");
                archive->setObjectName("previewArchive");
                archive->setAutoDefault(false);
                archive->setToolTip("Check this version and list ZIP, tar or gzip tar entries · 8 MiB maximum · Nothing extracted to disk");
                archive->installEventFilter(search);
                bar->insertWidget(bar->indexOf(find), archive);
                connect(archive, &QPushButton::clicked, this, [=, this] {
                    openPrivateArchive(this, {source, origin->text(), guard, id, selection, kept, scope});
                });
                auto *photo = new QPushButton("Read JPEG photo…");
                photo->setObjectName("previewPhoto");
                photo->setAutoDefault(false);
                photo->setToolTip("Check this version again and decode a private JPEG preview · 8 MiB, 16 MP maximum");
                photo->installEventFilter(search);
                bar->insertWidget(bar->indexOf(find), photo);
                connect(photo, &QPushButton::clicked, this, [=, this, size = snapshot.largeSize ? snapshot.largeSize : snapshot.binarySize] {
                    openPrivatePhoto(this, {source, origin->text(), guard, id, selection, kept, scope}, size);
                });
            }
            if (snapshot.largeSize || (mode != "120000" && snapshot.text && !snapshot.text->isEmpty())) {
                if (snapshot.largeSize)
                    note->setText("Read this exact version again, up to 8 MiB. Choose a UTF-8 table, JPEG (up to 16 MP) or archive listing. Nothing extracted to disk.");
                for (const char separator : {',', '\t'}) {
                    const QString name = separator == ',' ? "CSV" : "TSV";
                    auto *table = new QPushButton((snapshot.largeSize ? "Read " : "") + name + "…");
                    table->setObjectName("preview" + name);
                    table->setAutoDefault(false);
                    table->setToolTip(snapshot.largeSize ? "Read this file version as a table" : "Show this snapshot as a table without a new read");
                    table->installEventFilter(search);
                    bar->insertWidget(bar->indexOf(find), table);
                    connect(table, &QPushButton::clicked, this, [=, this, text = snapshot.text, size = snapshot.largeSize] {
                        openPrivateTable(this, {source, origin->text(), guard, id, selection, kept, scope}, separator, text, size);
                    });
                }
            }
            if (file && snapshot.binarySize > 0 && snapshot.binarySize <= 65536) {
                auto *bytes = new QPushButton("Read bytes as hex");
                bytes->setObjectName("readPrivateBytes");
                bytes->setAutoDefault(false);
                bar->insertWidget(0, bytes);
                note->setText("Binary contents are private. Each format checks this exact version again. Nothing is run or extracted to disk.");
                connect(bytes, &QPushButton::clicked, this, [readHex, bytes, size = snapshot.binarySize] { readHex(size, bytes); });
                return;
            }
            if (!snapshot.text) return;
            const auto text = visibleMessage(*snapshot.text);
            body->setPlainText(text);
            if (kept) kept->offer(this, keep, compare, state, guard, id, selection, source,
                                  *snapshot.text, snapshot.identity, snapshot.digest, scope);
            find->setEnabled(!text.isEmpty());
            if (mode != "120000" && !text.isEmpty()) {
                format->show();
                connect(format, &QComboBox::currentIndexChanged, pages,
                        [pages, format, note, body, text, source = *snapshot.text, raw = note->text(),
                         markdown = QPointer<PrivateMarkdown>{}, json = QPointer<PrivateDocument>{},
                         hex = QPointer<PrivateHex>{}](int page) mutable {
                    QWidget *view = body;
                    QString help = raw;
                    if (page == 1) {
                        if (!markdown) {
                            markdown = new PrivateMarkdown(text);
                            pages->addWidget(markdown);
                        }
                        view = markdown;
                        help = "Read-only Markdown · images omitted, links inactive, HTML not rendered. Use Raw text to inspect the source.";
                    } else if (page == 2) {
                        if (!json) {
                            JsonLayout layout(source);
                            const auto error = layout.format();
                            if (error.isEmpty()) {
                                json = layout.view();
                                pages->addWidget(json);
                            } else {
                                const QSignalBlocker block(format);
                                format->setCurrentIndex(0);
                                help = error + "\nShowing Raw text · read only, controls visible, links inactive.";
                            }
                        }
                        if (json) {
                            view = json;
                            help = "Read-only JSON · original key order, duplicates, escapes and numbers. Copy gives displayed text, including indentation and visible control codes.";
                        }
                    } else if (page == 3) {
                        if (!hex) {
                            hex = new PrivateHex(source.toUtf8());
                            pages->addWidget(hex);
                        }
                        view = hex;
                        help = PrivateHex::description();
                    }
                    pages->setCurrentWidget(view);
                    note->setText(help);
                    view->setFocus();
                });
                if (initial != Raw) format->setCurrentIndex(initial);
            }
            if (pages->currentWidget() == body) body->setFocus();
        };
        if (verified) {
            present(*verified);
            if (keep && keep->isEnabled() && !keep->isHidden()) keep->click();
            else open();
            return;
        }
        open();
        if (initial == Hex) {
            readHex(byteSize, nullptr);
            return;
        }
        const auto command = file ? QStringList{"files-read", id} : QStringList{working ? "working-read" : "staged-read", id, pin};
        fetch(this, command + guard, [=](const QJsonObject &data) {
            present(decode(data, id, pin, selection, type, mode));
        }, QJsonDocument(selection).toJson(QJsonDocument::Compact));
    }
};

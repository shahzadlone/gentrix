#include "private_table.h"
#include "delimited.h"
#include "fetch.h"
#include "kept_files.h"
#include "local_field.h"
#include "visible_choice.h"
#include "visible_message.h"

#include <QAbstractTableModel>
#include <QClipboard>
#include <QComboBox>
#include <QFutureWatcher>
#include <QHeaderView>
#include <QPlainTextEdit>
#include <QShortcut>
#include <QSignalBlocker>
#include <QTableView>
#include <QVBoxLayout>
#include <QtConcurrentRun>
#include <algorithm>
#include <numeric>

namespace {
QString displayCell(const QString &value)
{
    auto text = visibleMessage(value);
    text.replace('\n', QStringLiteral("⟨U+000A⟩"));
    text.replace('\t', QStringLiteral("⟨U+0009⟩"));
    return text;
}

// No per-cell widgets, strings or persistent indexes. A row in the view is
// only a permutation of an original record number in this frozen snapshot.
class Records final : public QAbstractTableModel {
public:
    Delimited source;
    int rowCount(const QModelIndex &parent = {}) const override { return parent.isValid() ? 0 : order.size(); }
    int columnCount(const QModelIndex &parent = {}) const override { return parent.isValid() ? 0 : source.columns(); }
    int original(int row) const { return order.at(row); }
    void replace(QList<int> rows)
    {
        beginResetModel();
        order = std::move(rows);
        endResetModel();
    }
    QVariant headerData(int section, Qt::Orientation orientation, int role) const override
    {
        if (role != Qt::DisplayRole || section < 0) return {};
        if (orientation == Qt::Horizontal) return QString("Column %1").arg(section + 1);
        if (section >= order.size()) return {};
        return original(section) + 1;
    }
    QVariant data(const QModelIndex &index, int role) const override
    {
        if (!index.isValid()) return {};
        if (role == Qt::AccessibleDescriptionRole)
            return QString("Source record %1, column %2").arg(original(index.row()) + 1).arg(index.column() + 1);
        if (role != Qt::DisplayRole) return {};
        return displayCell(source.cell(original(index.row()), index.column()));
    }

private:
    QList<int> order;
};

QList<int> arrange(const Delimited &source, const QString &term, int column, int sort)
{
    QList<int> rows;
    rows.reserve(source.rows());
    QList<QString> keys;
    if (sort) keys.resize(source.rows());
    for (int i = 0; i < source.rows(); ++i) {
        if (sort || !term.isEmpty()) {
            auto value = source.cell(i, column);
            if (!term.isEmpty() && !value.contains(term, Qt::CaseInsensitive)) continue;
            if (sort) keys[i] = std::move(value);
        }
        rows.append(i);
    }
    if (sort) {
        std::sort(rows.begin(), rows.end(), [&](int a, int b) {
            const int diff = keys.at(a).compare(keys.at(b));
            return diff ? (sort == 1 ? diff < 0 : diff > 0) : a < b;
        });
    }
    return rows;
}

struct Snapshot {
    Delimited records;
    QString failure;
};

Snapshot decode(int code, const QByteArray &raw, const QString &project, const QJsonObject &key, int size, char delimiter)
{
    const auto data = QJsonDocument::fromJson(raw).object();
    if (data["refused"] == "stale") return {{}, "File or root changed. Refresh Files and choose the intended version."};
    if (data["refused"] == "unsupported") return {{}, "Not a UTF-8 table. Binary data and NUL are not supported."};
    if (code || data["project"] != project || data["selection"] != key || data["size"] != QString::number(size))
        return {{}, "Cannot verify this file version. Check permissions and refresh Files."};
    auto bytes = QByteArray::fromBase64(data["bytes"].toString().toLatin1(), QByteArray::AbortOnBase64DecodingErrors);
    if (bytes.size() != size) return {{}, "Incomplete file. No table shown."};
    return {Delimited::parse(std::move(bytes), delimiter), {}};
}

class Table final : public QDialog {
public:
    Table(QDialog *parent, const TableFile &file, char delimiter) : QDialog(parent), file(file), delimiter(delimiter)
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setObjectName("privateTable");
        setWindowTitle(delimiter == ',' ? "CSV · Private snapshot" : "TSV · Private snapshot");
        resize(910, 580);
        auto *layout = new QVBoxLayout(this);
        auto *origin = new QLabel(file.origin);
        origin->setTextFormat(Qt::PlainText);
        origin->setWordWrap(true);
        layout->addWidget(origin);
        version->setObjectName("tableVersion");
        version->setTextFormat(Qt::PlainText);
        version->setWordWrap(true);
        version->hide();
        layout->addWidget(version);
        status->setObjectName("tableStatus");
        status->setWordWrap(true);
        status->setTextFormat(Qt::PlainText);
        layout->addWidget(status);
        auto *bar = new QHBoxLayout;
        column->setObjectName("tableColumn");
        column->setAccessibleName("Column for filtering and sorting");
        column->setSizeAdjustPolicy(QComboBox::AdjustToContents);
        column->setMinimumContentsLength(12);
        bar->addWidget(column);
        filter->setObjectName("tableFilter");
        filter->setMaxLength(256);
        filter->setPlaceholderText("Filter this column · Enter to apply");
        filter->setAccessibleName("Filter this column, case insensitive");
        filter->setClearButtonEnabled(true);
        bar->addWidget(filter, 1);
        sort->setObjectName("tableSort");
        sort->setAccessibleName("Sort this column as text");
        sort->setMinimumContentsLength(18);
        sort->addItems({"Source order", "Ascending text", "Descending text"});
        bar->addWidget(sort);
        apply->setObjectName("applyTable");
        reset->setObjectName("resetTable");
        bar->addWidget(apply);
        bar->addWidget(reset);
        layout->addLayout(bar);
        grid->setObjectName("tableCells");
        grid->setAccessibleName("Read-only table. Row labels are original record numbers. First record included.");
        grid->setEditTriggers(QAbstractItemView::NoEditTriggers);
        grid->setSelectionMode(QAbstractItemView::SingleSelection);
        grid->setSelectionBehavior(QAbstractItemView::SelectItems);
        grid->setWordWrap(false);
        grid->setTabKeyNavigation(false);
        grid->setAlternatingRowColors(true);
        grid->verticalHeader()->setSectionResizeMode(QHeaderView::Fixed);
        grid->verticalHeader()->setMinimumWidth(fontMetrics().horizontalAdvance("00000000"));
        grid->horizontalHeader()->setDefaultSectionSize(190);
        grid->setModel(&model);
        layout->addWidget(grid, 1);
        where->setObjectName("tablePosition");
        where->setTextFormat(Qt::PlainText);
        layout->addWidget(where);
        value->setObjectName("tableValue");
        value->setAccessibleName("Selected cell · complete displayed text, controls shown as code points");
        value->setReadOnly(true);
        value->setTabChangesFocus(true);
        value->setMaximumHeight(fontMetrics().lineSpacing() * 4 + 12);
        layout->addWidget(value);
        auto *footer = new QHBoxLayout;
        auto *note = new QLabel("First record included. No formulas run here. Copy gives displayed text, including visible control codes.");
        note->setWordWrap(true);
        footer->addWidget(note, 1);
        copy->setObjectName("copyTableCell");
        copy->setEnabled(false);
        auto *close = new QPushButton("Close");
        footer->addWidget(copy);
        keep->setObjectName("keepTable");
        keep->setAutoDefault(false);
        keep->hide();
        footer->addWidget(keep);
        footer->addWidget(close);
        layout->addLayout(footer);
        for (auto *button : {copy, close, apply, reset}) button->setAutoDefault(false);
        connect(close, &QPushButton::clicked, this, &QDialog::reject);
        connect(grid->selectionModel(), &QItemSelectionModel::selectionChanged, this, [this] { selected(); });
        connect(grid->selectionModel(), &QItemSelectionModel::currentChanged, this, [this] { selected(); });
        connect(grid->horizontalScrollBar(), &QScrollBar::valueChanged, &activation, &ButtonActivation::cancel);
        choice.bind(copy, where, [this] {
            if (!grid->visualRect(grid->currentIndex()).intersects(grid->viewport()->rect())) {
                grid->scrollTo(grid->currentIndex(), QAbstractItemView::PositionAtCenter);
                where->setText("Cell shown · Check the preview and repeat the action.");
                announce(where, where->text());
                return;
            }
            QApplication::clipboard()->setText(value->toPlainText());
            describe();
            announce(where, "Displayed cell copied.");
        });
        auto *shortcut = new QShortcut(QKeySequence::Copy, grid);
        shortcut->setContext(Qt::WidgetShortcut);
        connect(shortcut, &QShortcut::activated, copy, &QPushButton::click);
        shortcut->setAutoRepeat(false);
        connect(apply, &QPushButton::clicked, this, [this] { project(); });
        connect(filter, &QLineEdit::returnPressed, apply, &QPushButton::click);
        connect(column, &QComboBox::currentIndexChanged, this, [this] { activation.cancel(); });
        connect(sort, &QComboBox::currentIndexChanged, this, [this] { activation.cancel(); });
        connect(filter, &QLineEdit::textChanged, this, [this] { activation.cancel(); });
        connect(reset, &QPushButton::clicked, this, [this] {
            filter->resetQuery();
            sort->setCurrentIndex(0);
            project();
        });
        busy(true);
        open();
    }

    void load(QFuture<Snapshot> task)
    {
        auto *watch = new QFutureWatcher<Snapshot>(this);
        connect(watch, &QFutureWatcher<Snapshot>::finished, this, [this, watch] {
            watch->deleteLater();
            auto snapshot = watch->result();
            if (snapshot.failure.isEmpty()) snapshot.failure = snapshot.records.error();
            if (!snapshot.failure.isEmpty()) {
                status->setText(snapshot.failure);
                announce(status, snapshot.failure);
                return;
            }
            model.source = std::move(snapshot.records);
            for (int i = 1; i <= model.source.columns(); ++i) column->addItem(QString("Column %1").arg(i));
            QList<int> initial(model.source.rows());
            std::iota(initial.begin(), initial.end(), 0);
            publish(std::move(initial));
            if (file.kept)
                file.kept->offerTable(this, keep, version, file.guard, file.project, file.selection,
                                      file.source, delimiter == ',' ? "CSV" : "TSV");
        });
        watch->setFuture(task);
    }

private:
    void busy(bool active)
    {
        activation.cancel();
        for (QWidget *widget : QList<QWidget *>{filter, column, sort, apply, reset, grid}) widget->setEnabled(!active);
        if (active) copy->setEnabled(false);
    }

    void project()
    {
        busy(true);
        status->setText("Filtering and sorting this snapshot…");
        auto *watch = new QFutureWatcher<QList<int>>(this);
        connect(watch, &QFutureWatcher<QList<int>>::finished, this, [this, watch] {
            watch->deleteLater();
            publish(watch->future().takeResult());
        });
        watch->setFuture(QtConcurrent::run(arrange, model.source, filter->text(), column->currentIndex(), sort->currentIndex()));
    }

    void publish(QList<int> order)
    {
        displayed = {};
        const int next = order.indexOf(sourceRow);
        {
            const QSignalBlocker block(grid->selectionModel());
            model.replace(std::move(order));
            grid->setCurrentIndex(model.index(next, sourceColumn));
        }
        busy(false);
        QString report = QString("%1 of %2 records · %3 columns · %4").arg(model.rowCount()).arg(model.source.rows())
                             .arg(model.columnCount()).arg(sort->currentText());
        if (sort->currentIndex()) report += " · " + column->currentText();
        if (!filter->text().isEmpty()) report += " · Filtered by " + column->currentText();
        status->setText(report);
        if (next < 0) {
            value->clear();
            where->setText(QString("Source record %1 is outside the filter. No substitute selected.").arg(sourceRow + 1));
            filter->setFocus();
        } else {
            grid->scrollTo(grid->currentIndex(), QAbstractItemView::PositionAtCenter);
            selected();
            grid->setFocus();
        }
        announce(status, status->text());
    }

    void describe()
    {
        where->setText(QString("Source record %1 · Column %2 · Visible row %3 of %4")
                       .arg(sourceRow + 1).arg(sourceColumn + 1).arg(grid->currentIndex().row() + 1).arg(model.rowCount()));
    }

    void selected()
    {
        activation.cancel();
        const auto index = grid->currentIndex();
        const bool valid = index.isValid() && grid->selectionModel()->isSelected(index);
        copy->setEnabled(valid);
        if (!valid) {
            displayed = {};
            value->clear();
            where->setText("No cell selected");
            return;
        }
        sourceRow = model.original(index.row());
        sourceColumn = index.column();
        describe();
        if (displayed != index) {
            displayed = index;
            value->setPlainText(index.data().toString());
        }
    }

    const TableFile file;
    const char delimiter;
    QLabel *version = new QLabel("Private table");
    QPushButton *keep = new QPushButton;
    Records model;
    QModelIndex displayed;
    int sourceRow = 0, sourceColumn = 0;
    QLabel *status = new QLabel("Checking the complete table snapshot…"), *where = new QLabel;
    QTableView *grid = new QTableView;
    QPlainTextEdit *value = new QPlainTextEdit;
    QComboBox *column = new QComboBox, *sort = new QComboBox;
    LocalField *filter = new LocalField;
    QPushButton *apply = new QPushButton("Apply"), *reset = new QPushButton("Reset"), *copy = new QPushButton("Copy displayed cell");
    ButtonActivation activation{this};
    VisibleChoice choice{grid, activation};
};
} // namespace

void openPrivateTable(QDialog *parent, const TableFile &file, char delimiter, const std::optional<QString> &text, int size)
{
    auto *table = new Table(parent, file, delimiter);
    if (text) {
        table->load(QtConcurrent::run([source = *text, delimiter] {
            return Snapshot{Delimited::parse(source.toUtf8(), delimiter), {}};
        }));
        return;
    }
    fetchOutput(table, QStringList{"files-read", file.project, "--table-source"} + file.guard,
        [table, project = file.project, selection = file.selection, size, delimiter](int code, QByteArray raw) {
            table->load(QtConcurrent::run(decode, code, std::move(raw), project, selection, size, delimiter));
        }, QJsonDocument(file.selection).toJson(QJsonDocument::Compact), 12 << 20);
}

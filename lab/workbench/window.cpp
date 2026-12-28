// Native presentation only. The host owns tools, rows, actions and authority.
#include <QtWidgets>
#include <QLocalSocket>
#include <optional>
#include "grid.hpp"

using Object = QJsonObject;
using Array = QJsonArray;
using Action = std::function<void(QString, Object)>;

static QString hostName(QString host) {
    if (!host.isEmpty()) host[0] = host[0].toUpper();
    return host;
}

static QPixmap weave() {
    // Gentrix Weave, in the coordinate system of design/marks/weave.svg.
    QPixmap mark(96, 96);
    mark.fill(Qt::transparent);
    QPainter p(&mark);
    p.setRenderHint(QPainter::Antialiasing);
    p.setPen(QPen(QColor("#47e78e"), 6, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    QPainterPath path(QPointF(83, 21));
    path.lineTo(58.5, 7); path.quadTo(51.5, 3, 44.5, 7); path.lineTo(27, 17);
    path.quadTo(13, 25, 13, 41); path.lineTo(13, 73); path.lineTo(44.5, 91);
    path.lineTo(69, 77); path.quadTo(83, 69, 83, 53); path.lineTo(83, 37); path.lineTo(55, 53);
    path.moveTo(27, 81); path.lineTo(27, 53); path.quadTo(27, 37, 41, 29); path.lineTo(69, 13);
    path.moveTo(83, 21); path.lineTo(48, 41); path.quadTo(41, 45, 41, 53);
    path.lineTo(41, 73); path.lineTo(62, 61); path.quadTo(69, 57, 69, 49); path.lineTo(69, 45);
    p.drawPath(path);
    return mark;
}

static const char style[] = R"(
QWidget { color: #e9f2ee; selection-color: #edfff4; selection-background-color: #23503d; }
QWidget#workbench, QSplitter::handle { background: #0c100f; }
QFrame#top, QFrame#rail, QFrame#bottom { background: #141a18; }
QFrame#panel { background: #161d1b; border: 1px solid #303b37; border-radius: 9px; }
QFrame#panel[active="true"] { border-color: #42b879; }
QLabel#brand { font-size: 24px; font-weight: 600; }
QLabel#title { font-weight: 600; font-size: 15px; }
QLabel#large { font-size: 24px; font-weight: 600; }
QLabel#section { font-size: 11px; color: #aabab3; font-weight: 700; letter-spacing: 1.6px; }
QLabel#muted, QLabel#message { color: #aec1b8; font-size: 13px; }
QLabel#message[error="true"] { color: #ffbf87; }
QLabel#mint { color: #5ceca1; font-weight: 600; }
QLabel#chip { background: #25352f; color: #aeebc9; padding: 3px 7px; border-radius: 5px; font-size: 12px; }
QLabel#tab { border-bottom: 2px solid #47e78e; padding: 10px 13px; font-weight: 600; }
QPushButton { background: #222c28; border: 1px solid #36443e; border-radius: 6px; padding: 5px 10px; font-weight: 500; }
QPushButton#flat { background: transparent; border-color: transparent; color: #bfd0c8; padding: 5px 7px; }
QPushButton#launch { text-align: left; padding: 8px; }
QPushButton:hover { background: #314239; border-color: #50675a; }
QPushButton#flat:hover { background: #283831; color: white; }
QPushButton:checked { background: #193e2c; color: #77f2ab; border-color: #357955; }
QPushButton#primary { background: #47e78e; color: #081a10; border-color: #47e78e; font-weight: 600; }
QPushButton#primary:hover { background: #80f7b6; }
QPushButton:focus, QPushButton#flat:focus, QPushButton#primary:focus { border-color: #b3ffd6; }
QPushButton:pressed { background: #20382c; }
QPushButton:disabled, QPushButton#primary:disabled { background: #1d2622; border-color: #2a3530; color: #82958b; }
QLineEdit { padding: 5px 8px; background: #0e1412; border: 1px solid #36433d; border-radius: 6px; }
QLineEdit:focus { border-color: #47e78e; }
QPlainTextEdit, QTableView, QListView { background: #101513; alternate-background-color: #151c19; border: none; outline: none; }
QPlainTextEdit { padding: 5px; }
QListWidget#navigation { background: transparent; }
QListWidget#navigation::item { padding: 8px; border-radius: 6px; }
QListWidget#navigation::item:hover { background: #222f29; }
QListWidget#navigation::item:selected { background: #1d3b2d; color: #82f6b4; }
QTableView { gridline-color: #25332c; }
QTableView::item { padding: 0px 7px; }
QTableView::item:selected { background: #214633; color: #c1ffda; }
QHeaderView::section { padding: 7px; background: #202a26; color: #bbd0c5; border: none; border-right: 1px solid #303f37; font-size: 13px; font-weight: 600; }
QScrollBar { background: #101513; width: 10px; height: 10px; }
QScrollBar::handle { background: #43544b; border-radius: 4px; min-height: 24px; min-width: 24px; }
QScrollBar::handle:hover, QSplitter::handle:hover { background: #488764; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
QMenu { background: #1c2521; border: 1px solid #41564a; padding: 5px; }
QMenu::item { padding: 6px 20px; }
QMenu::item:selected { background: #28563e; }
)";

static QFrame *frame(QString name) {
    auto *w = new QFrame;
    w->setObjectName(name);
    return w;
}

static QBoxLayout *box(QWidget *parent, bool vertical = false, int padding = 0, int gap = 7) {
    auto *l = new QBoxLayout(vertical ? QBoxLayout::TopToBottom : QBoxLayout::LeftToRight, parent);
    l->setContentsMargins(padding, padding, padding, padding);
    l->setSpacing(gap);
    return l;
}

static QLabel *label(QString text, QString name = {}, bool flexible = false) {
    auto *w = new QLabel;
    w->setTextFormat(Qt::PlainText);
    w->setText(text);
    w->setObjectName(name);
    if (flexible) w->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Preferred);
    return w;
}

static QPushButton *button(QString text, QString tip, std::function<void()> click, QString name = {}) {
    auto *b = new QPushButton(text);
    b->setObjectName(name);
    b->setCursor(Qt::PointingHandCursor);
    b->setToolTip(tip);
    b->setAccessibleName(tip);
    QObject::connect(b, &QPushButton::clicked, b, std::move(click));
    return b;
}

static void flag(QWidget *w, const char *property, bool value) {
    if (w->property(property).toBool() == value) return;
    w->setProperty(property, value);
    w->style()->unpolish(w);
    w->style()->polish(w);
    w->update();
}

static void inspect(QWidget *parent, QString title, QString text) {
    auto *dialog = new QDialog(parent);
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setWindowTitle(title);
    auto *layout = box(dialog, true, 16, 12);
    layout->addWidget(label(title, "title"));
    auto *body = new QPlainTextEdit(text);
    body->setReadOnly(true);
    body->setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
    layout->addWidget(body);
    layout->addWidget(button("Done", "Close", [dialog] { dialog->accept(); }), 0, Qt::AlignRight);
    dialog->resize(600, 480);
    dialog->open();
}

// Both representations share the same model and current index. No item widgets
// or per-cell copies, and no model reset when only the selected pin changes.
class Rows final : public QAbstractTableModel {
public:
    Array columns, rows;
    int rowCount(const QModelIndex &parent = {}) const override { return parent.isValid() ? 0 : rows.size(); }
    int columnCount(const QModelIndex &parent = {}) const override { return parent.isValid() ? 0 : columns.size(); }
    QVariant data(const QModelIndex &index, int role) const override {
        if (role != Qt::DisplayRole) return {};
        return rows.at(index.row()).toArray().at(index.column()).toString();
    }
    QVariant headerData(int n, Qt::Orientation direction, int role) const override {
        if (role != Qt::DisplayRole) return {};
        return direction == Qt::Horizontal ? columns.at(n).toString() : QString::number(n + 1);
    }
    void replace(Array header, Array page) {
        if (columns == header && rows == page) return;
        beginResetModel();
        columns = header;
        rows = page;
        endResetModel();
    }
};

class Cards final : public QStyledItemDelegate {
public:
    using QStyledItemDelegate::QStyledItemDelegate;
    QSize sizeHint(const QStyleOptionViewItem &, const QModelIndex &) const override { return {177, 102}; }
    void paint(QPainter *p, const QStyleOptionViewItem &opt, const QModelIndex &idx) const override {
        const bool chosen = opt.state & QStyle::State_Selected;
        const QRect r = opt.rect.adjusted(5, 5, -4, -4);
        p->save();
        p->setRenderHint(QPainter::Antialiasing);
        p->setPen(QColor(chosen ? "#47e78e" : "#32433a"));
        p->setBrush(QColor(chosen ? "#204632" : "#1a231f"));
        p->drawRoundedRect(r, 7, 7);
        for (int col = 0; col < qMin(idx.model()->columnCount(), 4); ++col) {
            auto text = idx.siblingAtColumn(col).data().toString();
            auto font = opt.font;
            if (col) {
                font.setPixelSize(12);
                text = idx.model()->headerData(col, Qt::Horizontal).toString() + "   " + text;
            } else font.setWeight(QFont::DemiBold);
            p->setFont(font);
            p->setPen(QColor(col ? "#b2c8bc" : "#ecfff3"));
            p->drawText(r.left() + 10, r.top() + 21 + col * 20,
                        p->fontMetrics().elidedText(text, Qt::ElideRight, r.width() - 20));
        }
        p->restore();
    }
};

class Pane final : public QFrame {
    Action request;
    Rows model;
    QTableView *table = new QTableView;
    QListView *cards = new QListView;
    QStackedWidget *views = new QStackedWidget;
    QLabel *empty = label("", "muted", true);
    QLabel *title = label("", "title", true), *host = label("", "chip");
    QLabel *detail = label("", "muted", true);
    QLineEdit *filter = new QLineEdit;
    QPushButton *grid, *list, *open, *copy, *share, *prev, *next, *up, *more;
    bool updating = false;
    bool has(QString op) const { return state["actions"].toArray().contains(op); }
    QString destination() const { return state["host"] == "home" ? "Peer" : "Home"; }
    QAbstractItemView *current() const { return state["view"] == "grid" ? static_cast<QAbstractItemView *>(cards) : table; }
    void responsive() {
        const bool small = width() < 420;
        more->setVisible(small && (has("copy") || !state["pin"].toString().isEmpty()));
        share->setVisible(!small && !state["pin"].toString().isEmpty());
        copy->setVisible(!small && has("copy"));
        list->setVisible(width() >= 315 || state["view"] == "grid");
        grid->setVisible(width() >= 315 || state["view"] != "grid");
    }
    void resizeEvent(QResizeEvent *event) override {
        QFrame::resizeEvent(event);
        responsive();
    }
    void menu(QPoint pos) {
        auto *m = new QMenu(this);
        m->setAttribute(Qt::WA_DeleteOnClose);
        if (has("open")) m->addAction("Open", this, [this] { request("open", {}); });
        if (has("copy")) m->addAction("Copy to " + destination() + "…", this, [this] { request("copy", {}); });
        if (selected() >= 0) {
            if (!state["pin"].toString().isEmpty())
                m->addAction("Share once", this, [this] { request("share", {}); });
            m->addAction("Copy row as text", this, [this] { copyRow(); });
        }
        m->addAction("Details", this, [this] { details(); });
        m->addSeparator();
        m->addAction("Refresh", this, [this] { request("refresh", {}); });
        m->popup(pos);
    }
    void copyRow() {
        QStringList values;
        for (auto v : model.rows.at(selected()).toArray()) values.append(v.toString());
        QApplication::clipboard()->setText(values.join('\t'));
    }
    bool eventFilter(QObject *w, QEvent *event) override {
        if (event->type() == QEvent::KeyPress) {
            auto *key = static_cast<QKeyEvent *>(event);
            if (w != filter && key->matches(QKeySequence::Copy)) {
                if (selected() >= 0) copyRow();
                return true;
            }
            if (key->key() == Qt::Key_Return || key->key() == Qt::Key_Enter) {
                if (!key->isAutoRepeat()) {
                    if (w == filter) request("filter", {{"query", filter->text()}});
                    else request("open", {});
                }
                return true;
            }
        }
        return QFrame::eventFilter(w, event);
    }
public:
    Object state;
    explicit Pane(Action action) : request(std::move(action)) {
        setObjectName("panel");
        setMinimumSize(215, 225);
        auto *layout = box(this, true, 10, 6);
        auto *heading = box(nullptr, false, 0, 4);
        layout->addLayout(heading);
        heading->addWidget(title, 1);
        heading->addWidget(host);
        heading->addWidget(button("↻", "Refresh  ·  Ctrl+R", [this] { request("refresh", {}); }, "flat"));
        heading->addWidget(button("×", "Close pane", [this] { request("close", {}); }, "flat"));
        auto *tools = box(nullptr, false, 0, 4);
        layout->addLayout(tools);
        tools->addWidget(up = button("↑", "Go up one level", [this] { request("up", {}); }));
        filter->setPlaceholderText("Filter   ·   Enter to apply");
        filter->setAccessibleName("Filter this pane");
        filter->setClearButtonEnabled(true);
        filter->installEventFilter(this);
        tools->addWidget(filter, 1);
        tools->addStretch(0);
        tools->addWidget(list = button("Table", "Show table", [this] { view("table"); }));
        tools->addWidget(grid = button("Grid", "Show grid", [this] { view("grid"); }));
        list->setCheckable(true);
        grid->setCheckable(true);
        table->setModel(&model);
        table->setAlternatingRowColors(true);
        table->setShowGrid(false);
        table->setWordWrap(false);
        table->verticalHeader()->hide();
        table->verticalHeader()->setDefaultSectionSize(32);
        table->horizontalHeader()->setDefaultAlignment(Qt::AlignLeft | Qt::AlignVCenter);
        table->horizontalHeader()->setStretchLastSection(true);
        cards->setModel(&model);
        cards->setSelectionModel(table->selectionModel());
        cards->setViewMode(QListView::IconMode);
        cards->setMovement(QListView::Static);
        cards->setResizeMode(QListView::Adjust);
        cards->setItemDelegate(new Cards(cards));
        for (QAbstractItemView *v : {static_cast<QAbstractItemView *>(table), static_cast<QAbstractItemView *>(cards)}) {
            v->setSelectionMode(QAbstractItemView::SingleSelection);
            v->setSelectionBehavior(QAbstractItemView::SelectRows);
            v->setEditTriggers(QAbstractItemView::NoEditTriggers);
            v->setHorizontalScrollMode(QAbstractItemView::ScrollPerPixel);
            v->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
            v->setContextMenuPolicy(Qt::CustomContextMenu);
            v->installEventFilter(this);
            connect(v, &QAbstractItemView::doubleClicked, this, [this] { request("open", {}); });
            connect(v, &QWidget::customContextMenuRequested, this, [this, v](QPoint pos) {
                request("menu", {{"x", v->viewport()->mapToGlobal(pos).x()}, {"y", v->viewport()->mapToGlobal(pos).y()}});
            });
            views->addWidget(v);
        }
        connect(table->selectionModel(), &QItemSelectionModel::currentRowChanged, this, [this](QModelIndex now) {
            if (!updating && now.isValid()) request("select", {{"row", now.row()}});
        });
        empty->setAlignment(Qt::AlignCenter);
        empty->setWordWrap(true);
        views->addWidget(empty);
        views->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Ignored);
        layout->addWidget(views, 1);
        auto *meta = box(nullptr, false, 0, 4);
        layout->addLayout(meta);
        meta->addWidget(detail, 1);
        meta->addWidget(prev = button("‹", "Previous page", [this] { request("prev", {}); }, "flat"));
        meta->addWidget(next = button("›", "Next page", [this] { request("next", {}); }, "flat"));
        auto *actions = box(nullptr, false, 0, 5);
        layout->addLayout(actions);
        actions->addWidget(open = button("Open  ↵", "Open selection  ·  Enter", [this] { request("open", {}); }, "primary"));
        actions->addWidget(copy = button("", "Confirm a copy to the other host", [this] { request("copy", {}); }));
        actions->addWidget(share = button("Share once", "Allow one local inspector to read this row  ·  Ctrl+Shift+S", [this] { request("share", {}); }));
        actions->addWidget(more = button("•••", "More actions", [this] { menu(more->mapToGlobal(QPoint(0, more->height()))); }));
        actions->addStretch();
        actions->addWidget(button("Details", "Inspect selection  ·  Ctrl+I", [this] { details(); }, "flat"));
    }
    int selected() const { return state["selected"].toInt(-1); }
    int cursor() const { return current()->currentIndex().row(); }
    void focusRows() { current()->setFocus(); }
    void focusFilter() { if (has("filter")) { filter->setFocus(); filter->selectAll(); } }
    void view(QString mode) {
        list->setChecked(state["view"] != "grid");
        grid->setChecked(state["view"] == "grid");
        if (state["view"] != mode) request("view", {{"view", mode}});
    }
    void details() {
        QString text = "Host     " + host->text() + "\nPane     " + state["id"].toString() + "  ·  " + state["tool"].toString();
        for (const auto key : {"path", "target", "mime", "detail", "pin"}) {
            auto value = state[key].toString();
            if (!value.isEmpty()) text += "\n" + QString(key).leftJustified(9) + value;
        }
        if (selected() >= 0) {
            text += "\n\nSelected row  ·  " + QString::number(state["offset"].toInt() + selected() + 1) + "\n";
            auto values = model.rows.at(selected()).toArray();
            for (int i = 0; i < model.columnCount(); ++i)
                text += "\n" + model.columns.at(i).toString() + "\n" + values.at(i).toString() + "\n";
        }
        inspect(this, title->text(), text);
    }
    void showMenu(Object pos) { menu({pos["x"].toInt(), pos["y"].toInt()}); }
    void restoreSelection(int row) {
        QScopedValueRollback guard(updating, true);
        auto *selection = table->selectionModel();
        if (row < 0) selection->clear();
        else if (cursor() != row || !selection->hasSelection()) {
            auto index = model.index(row, 0);
            selection->setCurrentIndex(index, QItemSelectionModel::Rows | QItemSelectionModel::ClearAndSelect);
            current()->scrollTo(index);
        }
    }
    void sync(const Object &pane, int pendingRow = -1) {
        if (state == pane) return;
        QScopedValueRollback guard(updating, true);
        for (auto *m : findChildren<QMenu *>(Qt::FindDirectChildrenOnly)) m->close();
        bool focused = current()->hasFocus();
        bool newColumns = model.columns != pane["columns"].toArray();
        if (pane["query"].toString() == filter->text()) filter->setModified(false);
        else if (!filter->isModified()) filter->setText(pane["query"].toString());
        state = pane;
        title->setText(state["title"].toString());
        host->setText(hostName(state["host"].toString()));
        detail->setText(state["detail"].toString());
        filter->setVisible(has("filter"));
        up->setVisible(has("up"));
        model.replace(state["columns"].toArray(), state["rows"].toArray());
        if (newColumns) {
            for (int i = 0; i < model.columnCount(); ++i) {
                auto metrics = table->fontMetrics();
                int width = metrics.horizontalAdvance(model.columns.at(i).toString()) + 32;
                for (int r = 0; r < qMin(model.rowCount(), 12); ++r)
                    width = qMax(width, metrics.horizontalAdvance(model.rows.at(r).toArray().at(i).toString().left(64)) + 30);
                table->setColumnWidth(i, qBound(i ? 84 : 135, width, i ? 310 : 380));
            }
        }
        const bool isGrid = state["view"] == "grid";
        list->setChecked(!isGrid);
        grid->setChecked(isGrid);
        empty->setText(detail->text().isEmpty() ? "No rows" : detail->text());
        views->setCurrentWidget(model.rowCount() ? static_cast<QWidget *>(current()) : empty);
        restoreSelection(pendingRow >= 0 ? pendingRow : selected());
        if (focused && model.rowCount()) focusRows();
        prev->setVisible(has("prev"));
        next->setVisible(has("next"));
        open->setVisible(has("open"));
        copy->setText("Copy to " + destination() + "…");
        responsive();
    }
};

#include "row_tools.hpp"

class Workbench final : public QWidget {
    QLocalSocket socket;
    QTimer poll;
    struct Request { QString op, pane; int edit; };
    QQueue<Request> pending;
    // Coalesce repeated navigation only within the same acknowledged page.
    struct Navigation { QString pane; int row; QString then; Object args; };
    std::optional<Navigation> navigation;
    bool applying = false, busy = false, releasing = false, taking = false, parked = false;
    qint64 revision = -1, version = -1;
    std::optional<qint64> grant;
    QString owner, focus, left, right, destination = "home", root;
    qint64 provider = 0;
    QPushButton *rowButton, *reconnect;
    RowTools *dock = nullptr;
    QSplitter *deck = new QSplitter;
    QStringList order;
    QHash<QString, Pane *> panes;
    Array tools;
    int edits = 0, ratio = -1;
    QFrame *rail = frame("rail"), *shell = frame("panel");
    QStackedWidget *pages = new QStackedWidget;
    QSplitter *columns = new QSplitter, *workspace = new QSplitter(Qt::Vertical);
    QBoxLayout *launchers;
    QListWidget *navigator = new QListWidget;
    QLabel *status = label("Connecting…", "muted"), *message = label("", "message", true);
    QLabel *access = label("Read only", "muted"), *shellHost = label("", "chip"), *shellTitle = label("", "title");
    QLabel *split = label("", "muted"), *tab = label("Workspace", "tab");
    QPushButton *home, *peer, *park, *take, *run;
    ShellGrid *terminal = new ShellGrid;
    QLineEdit *draft = new QLineEdit;

    bool online() const { return socket.state() == QLocalSocket::ConnectedState; }
    bool shown() const { return isVisible() && !isMinimized(); }
    bool active() const { return online() && shown() && isActiveWindow() && revision >= 0 && !parked; }
    void note(QString text, bool error = false) {
        flag(message, "error", error);
        message->setText(text);
    }
    void writerUi() {
        bool writer = active() && grant.has_value();
        take->setText(writer ? "Release" : "Take control");
        take->setEnabled(active() && !taking && !releasing);
        access->setText(writer ? "You have control" : "Read only");
        run->setEnabled(writer);
        draft->setPlaceholderText(writer ? "Type one command   ·   Enter to run" : "Draft locally   ·   Take control to run");
    }
    void write(QString op, Object args = {}) {
        args["op"] = op;
        if (op != "state" && op != "release") {
            args["revision"] = revision;
            busy = true;
        }
        pending.enqueue({op, args.value("pane").toString(), edits});
        socket.write(QJsonDocument(args).toJson(QJsonDocument::Compact) + '\n');
    }
    void release() {
        bool needed = grant.has_value() || taking;
        grant.reset();
        taking = false;
        if (needed && !releasing && online()) {
            releasing = true;
            write("release");
        }
        writerUi();
    }
    void activity() {
        if (!active()) release();
        else writerUi();
    }
    void changeEvent(QEvent *e) override {
        QWidget::changeEvent(e);
        if (e->type() == QEvent::ActivationChange || e->type() == QEvent::WindowStateChange) activity();
    }
    void hideEvent(QHideEvent *e) override { release(); QWidget::hideEvent(e); }
    void closeEvent(QCloseEvent *e) override {
        release();
        if (!draft->text().isEmpty() && QMessageBox::question(this, "Unsent command",
            "Discard the local draft and close this window?", QMessageBox::Discard | QMessageBox::Cancel,
            QMessageBox::Cancel) != QMessageBox::Discard) e->ignore();
        else e->accept();
    }
    void refresh() {
        if (!online() || !shown() || !pending.isEmpty()) return;
        Object query;
        if (version >= 0) query["since"] = version;
        write("state", query);
    }
    void toggleControl() {
        if (grant) release();
        else if (active() && !busy && !taking && !releasing) {
            taking = true;
            writerUi();
            write("take");
        }
    }
    bool eventFilter(QObject *w, QEvent *e) override {
        if (w == columns && e->type() == QEvent::Resize && !right.isEmpty())
            QTimer::singleShot(0, this, [this] { if (!parked) sizeColumns(); });
        if (w == draft && e->type() == QEvent::KeyPress) {
            auto *k = static_cast<QKeyEvent *>(e);
            if (k->isAutoRepeat() && (k->key() == Qt::Key_Return || k->key() == Qt::Key_Enter)) return true;
        }
        return QWidget::eventFilter(w, e);
    }
    void submit() {
        if (!active() || !grant) { note("Draft kept locally. Take control before running a command.", true); return; }
        if (busy) { note("Waiting for the previous action. Draft retained.", true); return; }
        if (draft->text().contains('\n') || draft->text().contains('\r')) {
            note("Use a single command line. Nothing was sent.", true); return;
        }
        write("send", {{"grant", *grant}, {"text", draft->text()}});
    }
    void confirmCopy(QString id) {
        Object item = panes[id]->state;
        QString target = item["host"] == "home" ? "Peer" : "Home";
        auto *dialog = new QMessageBox(QMessageBox::Question, "Copy to " + target + "?", "",
                                        QMessageBox::Cancel, this);
        dialog->setAttribute(Qt::WA_DeleteOnClose);
        dialog->setTextFormat(Qt::PlainText);
        dialog->setText("Copy from " + hostName(item["host"].toString()) + " to the " + target + " root?\n\n"
                        + item["target"].toString() + "\n\nExisting items will not be replaced.");
        auto *approve = dialog->addButton("Copy to " + target, QMessageBox::AcceptRole);
        dialog->setDefaultButton(QMessageBox::Cancel);
        connect(dialog, &QDialog::finished, this, [this, dialog, approve, id, rev = revision, pin = item.value("pin")] {
            if (dialog->clickedButton() != approve) return;
            if (rev != revision || !panes.contains(id) || pin != panes[id]->state["pin"] || parked) {
                note("Selection changed. Review the item and confirm again.", true); return;
            }
            dispatch("copy", {{"pane", id}, {"confirmed", true}});
        });
        dialog->open();
    }
    void dispatch(QString op, Object args = {}) {
        if (applying || !online() || revision < 0 || (parked && op != "recover")) return;
        auto id = args.value("pane").toString();
        Pane *pane = panes.value(id);
        if (!id.isEmpty() && !pane) return;
        if (busy) {
            if (pane && navigation && navigation->pane == id) {
                if (op == "select") { navigation = Navigation{id, args["row"].toInt(), {}, {}}; return; }
                if (op == "open" || op == "menu") { navigation->then = op; navigation->args = args; return; }
            }
            if (op == "select") pane->restoreSelection(pane->selected());
            if (op == "ratio") sizeColumns();
            note("Waiting for the previous action. Try again when it finishes.", true);
            return;
        }
        if (pane) {
            if (op == "menu") { pane->showMenu(args); return; }
            if (op == "select") {
                auto row = args["row"].toInt();
                if (row == pane->selected()) return;
                navigation = Navigation{id, row, {}, {}};
            }
            if (op == "open" && !pane->state["actions"].toArray().contains("open")) {
                note("No opener for this selection. Use Details to inspect it."); return;
            }
            if (op == "copy" && !args["confirmed"].toBool()) { confirmCopy(id); return; }
            if (op == "select" || op == "open" || op == "copy" || op == "share") args["pin"] = pane->state["pin"];
        }
        if (op == "park") release();
        write(op, args);
    }
    void receive() {
        while (socket.canReadLine()) {
            auto reply = QJsonDocument::fromJson(socket.readLine()).object();
            if (pending.isEmpty() || reply.isEmpty()) { socket.abort(); return; }
            auto sent = pending.dequeue();
            if (sent.op == "release") releasing = false;
            else if (sent.op != "state") busy = false;
            auto s = reply["state"].toObject();
            if (reply.contains("error")) {
                if (sent.op == "take") taking = false;
                if (sent.op == "send") release();
                if (sent.op == "select") {
                    navigation.reset();
                    if (auto *p = panes.value(sent.pane)) p->restoreSelection(p->selected());
                }
                if (sent.op == "ratio") sizeColumns();
                note(reply["error"].toString(), true);
                version = -1;
                writerUi();
                continue;
            }
            if (s.isEmpty()) continue; // unchanged poll
            if (sent.op == "state" && busy) continue; // a newer snapshot will follow this action
            if (sent.op == "send" && sent.edit == edits) draft->clear();
            if (sent.op == "take" && taking && active() && s["writer"].toBool()) grant = s["grant"].toInteger();
            if (sent.op == "take") taking = false;
            if (!s["writer"].toBool() || grant != s["grant"].toInteger() || owner != s["owner"].toString()) grant.reset();
            apply(s, sent);
            if (!active()) release();
            if (!reply["notice"].toString().isEmpty()) note(reply["notice"].toString());
            if (sent.op != "state") trace("accepted " + sent.op + " " + QString::number(revision));
            if (sent.op == "take" && grant) draft->setFocus();
            if (sent.op == "select" && navigation) {
                auto nav = *navigation;
                navigation.reset();
                auto *p = panes.value(nav.pane);
                if (!p || !p->isVisible() || parked) continue;
                if (p->selected() != nav.row) dispatch("select", {{"pane", nav.pane}, {"row", nav.row}});
                if (!nav.then.isEmpty() && active()) dispatch(nav.then, nav.args);
            }
        }
    }
    void chooseHost(QString value) {
        destination = value;
        home->setChecked(value == "home");
        peer->setChecked(value == "peer");
    }
    void showTools(Array registered) {
        if (tools == registered) return;
        tools = registered;
        while (auto *item = launchers->takeAt(0)) { delete item->widget(); delete item; }
        for (auto tool : tools) {
            auto t = tool.toObject();
            auto name = t["label"].toString().replace("&", "&&");
            auto *b = button("+   " + name, "Launch on the chosen host", [this, id = t.value("id")] {
                dispatch("launch", {{"host", destination}, {"tool", id}});
            }, "launch");
            b->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Preferred);
            launchers->addWidget(b);
        }
    }
    void displayShell(Object pane) {
        shellHost->setText(hostName(pane["host"].toString()));
        shellTitle->setText(pane["title"].toString());
        terminal->display(pane);
    }
    void closeTools() {
        if (!dock) return;
        dock->hide();
        dock->deleteLater();
        dock = nullptr;
        rowButton->setChecked(false);
        trace("tools-closed");
    }
    bool eligible(Pane *p) const {
        return p && p->state["tool"] == "data" && !p->state["pin"].toString().isEmpty();
    }
    void toggleTools() {
        if (dock) { closeTools(); return; }
        auto *p = panes.value(focus);
        if (!eligible(p) || !active() || busy) {
            rowButton->setChecked(false);
            note("Select a row in a Data pane first.", true);
            return;
        }
        auto canShare = [this] { return active() && !busy && !navigation; };
        dock = new RowTools(root, p->state, revision, provider, canShare, [this] { closeTools(); });
        deck->addWidget(dock);
        deck->setSizes({deck->width() * 2 / 3, deck->width() / 3});
        dock->show();
        rowButton->setChecked(true);
        rowButton->setVisible(true);
    }
    void sizeColumns() {
        if (right.isEmpty()) { split->clear(); return; }
        int available = columns->width() - columns->handleWidth();
        QList<int> sizes;
        for (int i = 0; i < columns->count(); ++i) {
            auto *w = columns->widget(i);
            sizes.append(w == panes.value(left) ? available * ratio / 100 : w == panes.value(right) ? available * (100 - ratio) / 100 : 0);
        }
        columns->setSizes(sizes);
        split->setText(QString("%1 : %2").arg(ratio).arg(100 - ratio));
    }
    void arrange() {
        deck->setVisible(!left.isEmpty());
        columns->setVisible(!left.isEmpty());
        for (auto it = panes.begin(); it != panes.end(); ++it)
            it.value()->setVisible(it.key() == left || it.key() == right);
        if (left.isEmpty()) { split->clear(); return; }
        columns->insertWidget(0, panes[left]);
        if (!right.isEmpty()) columns->insertWidget(1, panes[right]);
        sizeColumns();
    }
    void highlight(QString id) {
        if (!order.contains(id)) return;
        focus = id;
        flag(shell, "active", id == order.first());
        for (auto it = panes.begin(); it != panes.end(); ++it) flag(it.value(), "active", it.key() == id);
        navigator->setCurrentRow(order.indexOf(id));
        rowButton->setVisible(dock || eligible(panes.value(focus)));
    }
    void visit(QString id) {
        if (parked || !order.contains(id)) return;
        if (auto *pane = panes.value(id)) {
            if (id != left && id != right) { right = id; arrange(); }
            pane->focusRows();
        } else draft->setFocus();
        highlight(id);
    }
    void apply(const Object &s, const Request &sent) {
        QScopedValueRollback guard(applying, true);
        bool first = revision < 0;
        auto previous = order;
        bool recovering = parked && !s["parked"].toBool();
        version = s["version"].toInteger();
        revision = s["revision"].toInteger();
        owner = s["owner"].toString();
        parked = s["parked"].toBool();
        provider = s["provider"].toInteger();
        reconnect->setVisible(!parked && !provider);
        if (!provider && !parked) trace("offline");
        if (dock && (parked || revision != dock->rev || provider != dock->provider)) closeTools();
        status->setText(QString("DefraDB   ·   r%1").arg(revision));
        tab->setText(parked ? "Workspace   /   Parked" : "Workspace");
        park->setText(parked ? "Recover tab" : "Park tab");
        park->setEnabled(true);
        rail->setEnabled(!parked);
        pages->setCurrentIndex(parked ? 1 : 0);
        showTools(s["tools"].toArray());
        order.clear();
        for (auto value : s["panes"].toArray()) {
            auto data = value.toObject();
            auto id = data["id"].toString();
            int index = order.size();
            order.append(id);
            if (index == 0) displayShell(data);
            else {
                if (!panes.contains(id)) {
                    auto *pane = new Pane([this, id](QString op, Object args) {
                        args["pane"] = id;
                        dispatch(op, args);
                    });
                    panes.insert(id, pane);
                    columns->addWidget(pane);
                }
                auto *p = panes[id];
                if (navigation && navigation->pane == id && (data["rows"] != p->state["rows"] || data["offset"] != p->state["offset"]))
                    navigation.reset();
                p->sync(data, navigation && navigation->pane == id ? navigation->row : -1);
            }
            if (index >= navigator->count()) navigator->addItem("");
            auto *item = navigator->item(index);
            auto text = QString("%1   %2\n      %3   ·   %4").arg(index + 1).arg(data["title"].toString(), hostName(data["host"].toString()), id);
            if (text != item->text()) item->setText(text);
        }
        while (navigator->count() > order.size()) delete navigator->takeItem(order.size());
        for (auto id : previous) if (!order.contains(id)) {
            if (auto *p = panes.take(id)) { p->hide(); p->deleteLater(); }
        }
        rowButton->setVisible(!parked && (dock || eligible(panes.value(focus))));
        if (parked) {
            displayShell({});
            split->clear();
            note("Tab parked. Recover with Ctrl+P. Your local command draft is retained.");
            writerUi();
            return;
        }
        bool changed = order != previous;
        if (changed) {
            if (!panes.contains(left)) left = panes.contains(right) ? right : order.value(1);
            if (sent.op == "open" && panes.contains(sent.pane)) left = sent.pane;
            if (order.size() <= 2) right.clear();
            else if (order.size() > previous.size() || !panes.contains(right) || right == left)
                right = order.last() == left ? order.at(1) : order.last();
        }
        bool resized = ratio != s["ratio"].toInt();
        ratio = s["ratio"].toInt();
        if (changed || recovering) arrange();
        else if (resized) sizeColumns();
        if (first || (changed && previous.size() <= 1)) workspace->setSizes({qMax(300, workspace->height() - 230), 220});
        if (first || !order.contains(focus)) focus = order.last();
        if ((sent.op == "launch" || sent.op == "open") && changed) focus = order.last();
        if (first || changed || recovering) {
            highlight(focus);
            if (!parked) visit(focus);
        }
        if (sent.op == "view" || sent.op == "filter" || sent.op == "open") visit(changed ? focus : sent.pane);
        if (first || changed || recovering) note(order.size() == 1 ? "Choose a host, then launch a tool beside the shell."
            : "↑ ↓   Select      Enter   Open      Right-click   Actions      Ctrl+L   Command");
        if (first || changed || recovering) trace("layout " + QString::number(revision));
        writerUi();
    }
    void shortcut(QString key, std::function<void()> handler) {
        auto *s = new QShortcut(QKeySequence(key), this);
        s->setAutoRepeat(false);
        connect(s, &QShortcut::activated, this, std::move(handler));
    }
    void help() {
        inspect(this, "Keyboard & actions",
            "Alt+H / Alt+P     Choose Home or Peer for new panes\nAlt+N             Launch the first tool\n"
            "Ctrl+1 … 9        Focus a numbered pane\nCtrl+J            Focus the newest table\nCtrl+Tab          Cycle panes\n"
            "Ctrl+P            Park or recover the tab\n\nArrow keys        Select a row or card\nEnter             Open the selection\n"
            "Ctrl+G            Switch grid / table\nCtrl+F            Filter, then Enter to apply\nCtrl+R            Refresh the active pane\n"
            "Ctrl+I            Inspect selection and pin\nCtrl+C            Copy selected row as text\n"
            "Ctrl+Shift+S      Share one row once with a local inspector\n"
            "Ctrl+Shift+E      Open or close Row tools on Data · Alt+1 … 9 to share with one tool\n"
            "Ctrl+Shift+R      Reconnect Files and Data if the provider stopped\n\n"
            "Ctrl+L            Focus the local command draft\nCtrl+Shift+T      Take or release shell control\nEnter             Run only while in control\n\n"
            "Control is released when this window loses focus.\nRight-click a row for actions. Drag the dividers to resize.");
    }
    void shortcuts() {
        shortcut("F1", [this] { help(); });
        shortcut("Ctrl+P", [this] { dispatch(parked ? "recover" : "park"); });
        shortcut("Ctrl+Shift+T", [this] { toggleControl(); });
        shortcut("Ctrl+L", [this] { visit(order.value(0)); });
        shortcut("Ctrl+J", [this] { if (!panes.isEmpty()) visit(order.last()); });
        shortcut("Ctrl+Tab", [this] { if (!order.isEmpty()) visit(order[(order.indexOf(focus) + 1) % order.size()]); });
        for (int i = 0; i < 9; ++i) shortcut(QString("Ctrl+%1").arg(i + 1), [this, i] { visit(order.value(i)); });
        shortcut("Alt+H", [this] { chooseHost("home"); });
        shortcut("Alt+P", [this] { chooseHost("peer"); });
        shortcut("Alt+N", [this] { if (!tools.isEmpty()) dispatch("launch", {{"host", destination}, {"tool", tools.first().toObject()["id"]}}); });
        shortcut("Ctrl+F", [this] { if (auto *p = panes.value(focus)) p->focusFilter(); });
        shortcut("Ctrl+R", [this] { if (panes.contains(focus)) dispatch("refresh", {{"pane", focus}}); });
        shortcut("Ctrl+G", [this] { if (auto *p = panes.value(focus)) p->view(p->state["view"] == "grid" ? "table" : "grid"); });
        shortcut("Ctrl+I", [this] { if (auto *p = panes.value(focus); p && !parked) p->details(); });
        shortcut("Ctrl+Shift+E", [this] { toggleTools(); });
        shortcut("Ctrl+Shift+R", [this] { if (!provider) dispatch("register"); });
        shortcut("Ctrl+Shift+S", [this] {
            auto *p = panes.value(focus);
            if (p && !p->state["pin"].toString().isEmpty()) dispatch("share", {{"pane", focus}});
        });
    }
public:
    explicit Workbench(QString path) {
        root = QFileInfo(path).absolutePath();
        setObjectName("workbench");
        setWindowTitle("Gentrix · Workbench");
        auto logo = weave();
        setWindowIcon(logo);
        resize(1300, 850);
        auto *main = box(this, true, 0, 1);
        auto *top = frame("top");
        auto *head = box(top, false, 0, 12);
        head->setContentsMargins(17, 7, 15, 7);
        auto *brand = label("");
        brand->setPixmap(logo.scaled(31, 31, Qt::KeepAspectRatio, Qt::SmoothTransformation));
        head->addWidget(brand);
        head->addWidget(label("Gentrix", "brand"));
        head->addSpacing(50);
        head->addWidget(tab);
        head->addStretch();
        head->addWidget(status);
        head->addWidget(reconnect = button("Connect tools", "Start the Files and Data provider", [this] { dispatch("register"); }));
        reconnect->hide();
        head->addWidget(rowButton = button("Row tools", "Share with one selected tool  ·  Ctrl+Shift+E", [this] { toggleTools(); }));
        rowButton->setCheckable(true);
        rowButton->hide();
        head->addWidget(button("Keys   F1", "Show shortcuts", [this] { help(); }, "flat"));
        head->addWidget(park = button("Park tab", "Park or recover this tab  ·  Ctrl+P", [this] { dispatch(parked ? "recover" : "park"); }));
        park->setEnabled(false);
        main->addWidget(top);
        auto *center = box(nullptr, false, 0, 0);
        main->addLayout(center, 1);
        rail->setFixedWidth(202);
        center->addWidget(rail);
        auto *side = box(rail, true, 13, 10);
        side->addSpacing(4);
        side->addWidget(label("LAUNCH ON", "section"));
        auto *hosts = box(nullptr, false, 0, 4);
        side->addLayout(hosts);
        hosts->addWidget(home = button("Home", "Launch on Home  ·  Alt+H", [this] { chooseHost("home"); }), 1);
        hosts->addWidget(peer = button("Peer", "Launch on Peer  ·  Alt+P", [this] { chooseHost("peer"); }), 1);
        home->setCheckable(true);
        peer->setCheckable(true);
        chooseHost("home");
        side->addLayout(launchers = box(nullptr, true));
        side->addSpacing(10);
        side->addWidget(label("PANES", "section"));
        navigator->setObjectName("navigation");
        navigator->setSpacing(2);
        navigator->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        navigator->setTextElideMode(Qt::ElideRight);
        side->addWidget(navigator, 1);
        auto pick = [this](QListWidgetItem *item) { visit(order.value(navigator->row(item))); };
        connect(navigator, &QListWidget::itemClicked, this, pick);
        connect(navigator, &QListWidget::itemActivated, this, pick);
        side->addWidget(label("Ctrl+Tab   Cycle panes", "muted"));
        side->addWidget(label("Ctrl+P        Park / recover", "muted"));
        pages->setContentsMargins(10, 10, 10, 10);
        center->addWidget(pages, 1);
        pages->addWidget(workspace);
        auto *paused = frame("panel");
        auto *rest = box(paused, true, 20, 14);
        rest->addStretch();
        rest->addWidget(label("Workspace parked", "large"), 0, Qt::AlignCenter);
        rest->addWidget(label("Recover the tab to view its panes. Shell control stays off.", "muted"), 0, Qt::AlignCenter);
        rest->addWidget(button("Recover tab    Ctrl+P", "Recover workspace", [this] { dispatch("recover"); }, "primary"), 0, Qt::AlignCenter);
        rest->addStretch();
        pages->addWidget(paused);
        deck->setChildrenCollapsible(false);
        deck->setHandleWidth(10);
        deck->addWidget(columns);
        workspace->addWidget(deck);
        deck->hide();
        workspace->addWidget(shell);
        workspace->setChildrenCollapsible(false);
        workspace->setHandleWidth(10);
        workspace->setStretchFactor(0, 1);
        workspace->setStretchFactor(1, 0);
        columns->installEventFilter(this);
        columns->setChildrenCollapsible(false);
        columns->setHandleWidth(10);
        columns->setOpaqueResize(false);
        connect(columns, &QSplitter::splitterMoved, this, [this](int x, int) {
            if (applying || right.isEmpty()) return;
            int percent = qBound(25, qRound(x * 100.0 / (columns->width() - columns->handleWidth())), 75);
            if (percent == ratio) sizeColumns();
            else dispatch("ratio", {{"ratio", percent}});
        });
        auto *term = box(shell, true, 10, 6);
        auto *title = box(nullptr);
        term->addLayout(title);
        title->addWidget(label(">_", "mint"));
        title->addWidget(shellTitle);
        title->addWidget(shellHost);
        title->addStretch();
        title->addWidget(access);
        title->addWidget(take = button("Take control", "Take or release shell control  ·  Ctrl+Shift+T", [this] { toggleControl(); }));
        terminal->setAccessibleName("Shell screen");
        terminal->setMinimumHeight(90);
        QFont mono = QFontDatabase::systemFont(QFontDatabase::FixedFont);
        mono.setPixelSize(14);
        term->addWidget(terminal, 1);
        auto *input = box(nullptr);
        term->addLayout(input);
        input->addWidget(label("Ctrl+L", "muted"));
        draft->setAccessibleName("Command draft");
        draft->installEventFilter(this);
        draft->setFont(mono);
        input->addWidget(draft, 1);
        input->addWidget(run = button("Run   ↵", "Send one command", [this] { submit(); }, "primary"));
        connect(draft, &QLineEdit::textEdited, this, [this] { ++edits; });
        connect(draft, &QLineEdit::returnPressed, this, [this] { submit(); });
        auto *bottom = frame("bottom");
        auto *footer = box(bottom, false, 8, 12);
        footer->addSpacing(3);
        footer->addWidget(label("Gentrix", "mint"));
        footer->addWidget(message, 1);
        footer->addWidget(split);
        main->addWidget(bottom);
        shortcuts();
        connect(qApp, &QApplication::focusChanged, this, [this](QWidget *, QWidget *now) {
            if (!now || applying || order.isEmpty() || now->window() != this) return;
            if (shell->isAncestorOf(now)) highlight(order.first());
            for (auto it = panes.begin(); it != panes.end(); ++it) if (it.value()->isAncestorOf(now)) highlight(it.key());
        });
        connect(&poll, &QTimer::timeout, this, &Workbench::refresh);
        connect(&socket, &QLocalSocket::connected, this, [this] { poll.start(150); refresh(); });
        connect(&socket, &QLocalSocket::readyRead, this, &Workbench::receive);
        auto lost = [this] {
            poll.stop();
            grant.reset();
            closeTools();
            rowButton->hide();
            reconnect->hide();
            writerUi();
            status->setText("Disconnected");
            trace("disconnected");
            note("Connection lost. No input will be replayed. Check the host before reopening.", true);
        };
        connect(&socket, &QLocalSocket::disconnected, this, lost);
        connect(&socket, &QLocalSocket::errorOccurred, this, lost);
        writerUi();
        socket.connectToServer(path);
    }
    ~Workbench() override {
        disconnect(&socket, nullptr, this, nullptr);
        disconnect(qApp, nullptr, this, nullptr);
    }
};

int main(int argc, char **argv) {
    if (argc != 2) { qCritical("usage: gentrix-window SOCKET"); return 2; }
#ifdef GENTRIX_WEB
    QCoreApplication::setAttribute(Qt::AA_ShareOpenGLContexts);
#endif
    QApplication app(argc, argv);
    app.setApplicationName("Gentrix");
    app.setStyle("Fusion");
    QPalette palette;
    palette.setColor(QPalette::Window, QColor("#141a18"));
    palette.setColor(QPalette::Base, QColor("#101513"));
    palette.setColor(QPalette::Button, QColor("#222c28"));
    palette.setColor(QPalette::WindowText, QColor("#e9f2ee"));
    palette.setColor(QPalette::Text, QColor("#e9f2ee"));
    palette.setColor(QPalette::ButtonText, QColor("#e9f2ee"));
    palette.setColor(QPalette::PlaceholderText, QColor("#91a59a"));
    palette.setColor(QPalette::Highlight, QColor("#25513c"));
    app.setPalette(palette);
    QFont font = app.font();
    font.setPixelSize(14);
    app.setFont(font);
    app.setStyleSheet(QString::fromUtf8(style));
    Workbench window(QString::fromLocal8Bit(argv[1]));
    window.show();
    return app.exec();
}

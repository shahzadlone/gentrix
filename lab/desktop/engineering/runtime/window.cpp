// window /absolute/path/to/desktop.sock   (Qt6 Widgets + Network, no moc)
// Alt+1..3 spaces, Ctrl+1..4 tabs, Ctrl+G Gents, Alt+Left back, Ctrl+Tab next
// pane, Ctrl+L command line. Ctrl+T new tab, Ctrl+S split, Ctrl+P park,
// Ctrl+Shift+P recover. Ctrl+R start review, Ctrl+D deny; allow is pointer only.
#include <QtWidgets>
#include <QLocalSocket>
#include <algorithm>
#include <array>
#include <utility>
#include "returning/pending.hpp"

static const char style[] = R"(
QWidget { color: #edf4f1; selection-background-color: #236342; selection-color: white; }
QWidget#desk { background: #090f0e; }
QFrame#rail { background: #131b19; border-right: 1px solid #293530; }
QFrame#rule { background: #2c3934; }
QFrame#pane { background: #141d1b; border: 1px solid #33413b; border-radius: 11px; }
QFrame#pane[hot=true] { border-color: #49d894; }
QFrame#sample { background: #0a1310; border: 1px solid #344940; border-radius: 8px; }
QLabel#brand { font-size: 25px; font-weight: 600; }
QLabel#title { font-size: 21px; font-weight: 600; }
QLabel#headline { font-size: 25px; font-weight: 600; }
QLabel#muted { color: #a7bcb3; font-size: 14px; }
QLabel#caption { color: #99afa6; font-size: 12px; font-weight: 600; letter-spacing: 1.3px; }
QLabel#titleSmall { font-size: 16px; font-weight: 600; }
QLabel#mint { color: #59e9a7; font-weight: 600; }
QLabel#warning { color: #ffd092; }
QLabel#code, QLabel#word { font-family: monospace; font-size: 14px; color: #cddfd6; }
QLabel#word { font-size: 20px; color: #7ff3bb; }
QLabel#badge { color: #a4edcc; background: #1e3930; border-radius: 6px; padding: 5px 10px; font-size: 14px; }
QPlainTextEdit, QLineEdit { background: #090f0e; font-family: monospace; font-size: 14px;
                          border: 1px solid #2c3b35; border-radius: 7px; padding: 8px; }
QPlainTextEdit { border: none; padding: 7px 6px; }
QLineEdit:focus { border-color: #54cb92; }
QPushButton { background: #202d29; border: 1px solid #374941; border-radius: 7px; padding: 8px 13px; }
QPushButton#space, QPushButton#agent { text-align: left; padding: 12px 9px; background: transparent; border-color: transparent; }
QPushButton#agent { background: #1b2823; border-color: #34463e; }
QPushButton#agent[pending=true] { background: #312b20; color: #ffdb9f; border-color: #735a31; }
QPushButton#tab { background: #131c1a; border-color: #2a3631; padding: 9px 14px; }
QPushButton#space:checked, QPushButton#tab:checked { background: #193a2b; border-color: #327353; color: #a5f6c9; }
QPushButton:hover, QPushButton#tab:hover, QPushButton#space:hover, QPushButton#agent:hover { background: #2b4037; border-color: #5a836f; }
QPushButton#primary { color: #061d10; background: #46e69d; border-color: #46e69d; font-weight: 600; }
QPushButton#primary:hover { background: #80f5bd; }
QPushButton#allow { background: #163629; color: #85f1bd; border-color: #45946c; }
QPushButton#allow:hover { background: #205238; }
QPushButton:focus, QPushButton#tab:focus, QPushButton#space:focus, QPushButton#agent:focus { border-color: #ceffe7; }
QPushButton:disabled, QPushButton#primary:disabled, QPushButton#allow:disabled { background: #19221f; color: #889d94; border-color: #273630; }
QScrollBar { background: #0a100f; width: 10px; height: 10px; }
QScrollBar::handle { background: #41584d; border-radius: 4px; min-width: 24px; min-height: 24px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
)";

// Draw design/marks/weave.svg and design/trace.svg without an SVG dependency.
static QPixmap mark(bool weave) {
    QPixmap image(96, 96);
    image.fill(Qt::transparent);
    QPainter p(&image);
    p.setRenderHint(QPainter::Antialiasing);
    p.setPen(QPen(QColor("#46e69d"), 6, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    QPainterPath path;
    if (weave) {
        path.moveTo(83, 21); path.lineTo(58.5, 7); path.quadTo(51.5, 3, 44.5, 7); path.lineTo(27, 17);
        path.quadTo(13, 25, 13, 41); path.lineTo(13, 73); path.lineTo(44.5, 91);
        path.lineTo(69, 77); path.quadTo(83, 69, 83, 53); path.lineTo(83, 37); path.lineTo(55, 53);
        path.moveTo(27, 81); path.lineTo(27, 53); path.quadTo(27, 37, 41, 29); path.lineTo(69, 13);
        path.moveTo(83, 21); path.lineTo(48, 41); path.quadTo(41, 45, 41, 53);
        path.lineTo(41, 73); path.lineTo(62, 61); path.quadTo(69, 57, 69, 49); path.lineTo(69, 45);
    } else {
        path.moveTo(78, 29); path.lineTo(48, 11); path.lineTo(14, 31); path.lineTo(14, 65);
        path.lineTo(48, 85); path.lineTo(82, 65); path.lineTo(82, 46); path.lineTo(60, 46);
        path.moveTo(66, 35); path.lineTo(48, 25); path.lineTo(27, 37); path.lineTo(27, 60);
        path.moveTo(38, 42); path.lineTo(49, 51); path.lineTo(38, 60); path.moveTo(55, 60); path.lineTo(66, 60);
    }
    p.drawPath(path);
    p.end();
    return image.scaledToHeight(weave ? 36 : 26, Qt::SmoothTransformation);
}

static QLabel *label(QString text, const char *name = "") {
    auto *l = new QLabel;
    l->setObjectName(name);
    l->setTextFormat(Qt::PlainText);
    l->setText(text);
    return l;
}

static QFrame *frame(const char *name) {
    auto *f = new QFrame;
    f->setObjectName(name);
    return f;
}

static QVBoxLayout *column(QWidget *w, int inset, int space) {
    auto *box = new QVBoxLayout(w);
    box->setContentsMargins(inset, inset, inset, inset);
    box->setSpacing(space);
    return box;
}

static QHBoxLayout *row(QVBoxLayout *box, int space = 10) {
    auto *line = new QHBoxLayout;
    line->setSpacing(space);
    box->addLayout(line);
    return line;
}

static QPushButton *button(QString text, QString hint, const char *name = "") {
    auto *b = new QPushButton(text);
    b->setObjectName(name);
    b->setAutoDefault(false);
    b->setIconSize({36, 24});
    b->setCursor(Qt::PointingHandCursor);
    b->setToolTip(hint);
    return b;
}

static void flag(QWidget *widget, const char *name, bool on) {
    if (widget->property(name).toBool() == on) return;
    widget->setProperty(name, on);
    widget->style()->unpolish(widget);
    widget->style()->polish(widget);
    widget->update();
}

static QString phaseName(const QString &phase) {
    if (phase == "pending") return "Needs review";
    if (phase == "denied") return "Denied";
    if (phase == "verified") return "Verified";
    if (phase == "ready") return "Ready";
    if (phase == "offline") return "Offline";
    return "Check outcome";
}

struct Review : QFrame {
    QLabel *badge = label({}, "badge"), *headline = label({}, "headline"), *detail = label({});
    QLabel *word = label({}, "word"), *question, *fingerprint, *sha;
    QFrame *preview = frame("sample"), *identity = new QFrame, *proof = new QFrame;
    QPushButton *start = button("Start review    Ctrl+R", "Start a new Gents turn", "primary");
    QPushButton *deny = button("Deny    Ctrl+D", "Deny this call");
    QPushButton *allow = button("Allow once", "Allow this file creation only", "allow");

    static QLabel *identifier(QVBoxLayout *parent, const QString &title) {
        auto *value = label({}, "code");
        value->setAccessibleName(title);
        value->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
        parent->addWidget(label(title, "caption"));
        parent->addWidget(value);
        return value;
    }

    Review() {
        setObjectName("pane");
        setAccessibleName("Gents review");
        setFocusPolicy(Qt::StrongFocus);
        auto *body = column(this, 22, 15);
        auto *head = row(body);
        head->addWidget(label("Gents", "title"));
        head->addWidget(label("Tool review", "muted"));
        head->addStretch();
        head->addWidget(badge);
        body->addSpacing(7);
        body->addWidget(headline);
        detail->setWordWrap(true);
        body->addWidget(detail);
        auto *file = column(preview, 15, 11);
        auto *path = row(file);
        path->addWidget(label("/work/leaf.txt", "code"));
        path->addStretch();
        path->addWidget(label("NEW FILE", "caption"));
        file->addWidget(word);
        body->addWidget(preview);
        auto *scope = row(body);
        scope->addWidget(label("One call   ·   No overwrite", "muted"));
        scope->addStretch();
        scope->addWidget(label("Default: deny", "muted"));
        auto *ids = column(identity, 0, 7);
        question = identifier(ids, "QUESTION");
        ids->addSpacing(7);
        fingerprint = identifier(ids, "REQUEST FINGERPRINT");
        body->addWidget(identity);
        sha = identifier(column(proof, 0, 7), "FILE SHA-256");
        body->addWidget(proof);
        body->addStretch();
        body->addWidget(start);
        auto *choices = row(body);
        choices->addWidget(deny, 1);
        allow->setFocusPolicy(Qt::NoFocus);
        choices->addWidget(allow, 1);
    }

    void render(const QJsonObject &state, bool enabled) {
        const auto phase = state["phase"].toString();
        badge->setText(phaseName(phase));
        const QString operation = state["operation"].toString();
        if (operation == "review" || operation == "decide") {
            badge->setText(operation == "review" ? "Generating" : "Checking");
            headline->setText(operation == "review" ? "Preparing a proposal" : "Confirming the result");
            detail->setText("Keep working in the terminal. This pane updates when Gents responds.");
        } else if (phase == "ready") {
            headline->setText("Ready for review");
            detail->setText("Ask Gents to propose a new file. Inspect the contents before deciding whether to let it write.");
        } else if (phase == "pending") {
            headline->setText("Allow file creation?");
            detail->setText("Gents wants to write the exact text below. Only the first decision is saved.");
        } else if (phase == "denied") {
            headline->setText("Request denied");
            detail->setText("The denial was recorded. Starting another review asks Gents for a new proposal.");
        } else if (phase == "verified") {
            headline->setText("File verified");
            detail->setText("This file was created. Check its contents and SHA-256 independently in the shell.");
        } else {
            headline->setText(phase == "offline" ? "Review offline" : "Outcome uncertain");
            detail->setText("Check the saved record before acting. Do not repeat this request.");
        }
        auto digest = [](QString hex) { return hex.left(32) + "\n" + hex.mid(32); };
        const auto id = state["question"].toString(), hash = state["fingerprint"].toString();
        // A release after replacement cannot authorize the new question.
        if (question->text() != id || fingerprint->text() != digest(hash)) {
            deny->setDown(false);
            allow->setDown(false);
        }
        question->setText(id);
        fingerprint->setText(digest(hash));
        identity->setVisible(!id.isEmpty());
        sha->setText(digest(state["sha"].toString()));
        proof->setVisible(phase == "verified");
        word->setText(state["word"].toString());
        preview->setVisible(!word->text().isEmpty());
        start->setVisible(operation.isEmpty() && !state["historical"].toBool() && (phase == "ready" || phase == "denied"));
        start->setEnabled(enabled);
        for (auto *b : {deny, allow}) {
            b->setVisible(phase == "pending");
            b->setEnabled(enabled && !id.isEmpty() && !hash.isEmpty() && !word->text().isEmpty());
        }
    }
};

struct Shell : QFrame {
    int id;
    QLabel *pid = label({}, "muted");
    QPlainTextEdit *output = new QPlainTextEdit;
    QLineEdit *line = new QLineEdit;
    QPushButton *run = button("Run", "Send one line   Enter", "primary");
    QString text;

    explicit Shell(int pane) : id(pane) {
        setObjectName("pane");
        auto *box = column(this, 11, 10);
        auto *head = row(box, 8);
        auto *icon = label({});
        icon->setPixmap(mark(false));
        head->addWidget(icon);
        const auto name = QString("Terminal %1").arg(id + 1);
        head->addWidget(label(name, "titleSmall"));
        head->addStretch();
        head->addWidget(pid);
        output->setAccessibleName(name + " output");
        output->setLineWrapMode(QPlainTextEdit::NoWrap);
        output->setTabChangesFocus(true);
        output->setReadOnly(true);
        box->addWidget(output, 1);
        auto *prompt = row(box, 7);
        line->setAccessibleName(name + " command");
        line->setPlaceholderText("Enter a command");
        // One byte over the limit: never execute a silently truncated paste.
        line->setMaxLength(4096);
        prompt->addWidget(line, 1);
        prompt->addWidget(run);
        connect(line, &QLineEdit::returnPressed, run, &QPushButton::click);
    }

    void render(const QJsonObject &data, bool enabled) {
        pid->setText(QString("PID %1").arg(data["shell"].toInt()));
        const auto next = data["text"].toString();
        if (text != next) {
            text = next;
            auto *scroll = output->verticalScrollBar();
            const int previous = scroll->value();
            const bool follow = previous == scroll->maximum();
            output->setPlainText(text);
            scroll->setValue(follow ? scroll->maximum() : previous);
        }
        line->setReadOnly(!enabled);
        run->setEnabled(enabled);
    }
};

// The same cell coordinates drive the actual grid and both miniature maps.
static QRect cell(int index, int total) {
    if (total == 1) return {0, 0, 2, 2};
    if (total == 2 || (total == 3 && index == 0)) return {index, 0, 1, 2};
    if (total == 3) return {1, index - 1, 1, 1};
    return {index % 2, index / 2, 1, 1};
}

static constexpr int Agent = -1;
struct Tab : QWidget {
    int id, focused = 0;
    bool parked = false;
    QPushButton *key;
    QGridLayout *grid = new QGridLayout;
    QVector<Shell *> shells;
    Review *review;

    Tab(int number, bool mixed) : id(number), key(button({}, {}, "tab")), review(mixed ? new Review : nullptr) {
        auto *line = new QHBoxLayout(this);
        line->setContentsMargins(0, 0, 0, 0);
        line->setSpacing(12);
        grid->setSpacing(12);
        line->addLayout(grid, 3);
        if (review) line->addWidget(review, 2);
        key->setCheckable(true);
    }

    Shell *shell(int pane) const {
        for (auto *s : shells) if (s->id == pane) return s;
        return nullptr;
    }

    void arrange() {
        const int n = shells.size();
        for (auto *s : shells) grid->removeWidget(s);
        for (int i = 0; i < n; ++i) {
            const auto r = cell(i, n);
            grid->addWidget(shells[i], r.y(), r.x(), r.height(), r.width());
            shells[i]->show();
        }
        for (int i : {0, 1}) {
            grid->setColumnStretch(i, 1);
            grid->setRowStretch(i, 1);
        }
    }

    QIcon map(int selected) const {
        QPixmap pix(36, 24);
        pix.fill(Qt::transparent);
        QPainter p(&pix);
        auto draw = [&p, selected](QRect bounds, int pane) {
            p.setPen(QColor("#7fb39b"));
            p.setBrush(QColor(pane == selected ? "#48df99" : "#233931"));
            p.drawRoundedRect(bounds.adjusted(1, 1, -2, -2), 1, 1);
        };
        const int width = review ? 11 : 18;
        for (int i = 0; i < shells.size(); ++i) {
            const auto r = cell(i, shells.size());
            draw({width*r.x(), 12*r.y(), width*r.width(), 12*r.height()}, shells[i]->id);
        }
        if (review) draw({22, 0, 14, 24}, Agent);
        p.end();
        return QIcon(pix);
    }

    void highlight() {
        for (auto *s : shells) flag(s, "hot", s->id == focused);
        if (review) flag(review, "hot", focused == Agent);
        key->setIcon(map(focused));
    }

    void resume() {
        if (auto *s = shell(focused)) s->line->setFocus();
        else if (review) review->setFocus();
    }

    void cycle() {
        const int count = shells.size() + (review != nullptr);
        const int index = focused == Agent ? shells.size() : shells.indexOf(shell(focused));
        const int next = (index + 1) % count;
        focused = next == shells.size() ? Agent : shells[next]->id;
        resume();
    }
};

// One ordered layout/input stream plus an independent model call per space.
// Only the ordered stream renders snapshots. A late model reply cannot rewind it.
// Tabs, editors, scroll positions and drafts stay with their original keeper epoch.
struct Space : QWidget {
    const QString code, path;
    PendingLayout pending{path, code};
    QPushButton *resumeLayout = button("Finish request", "Send the original request once   Ctrl+Enter");
    QPushButton *dismissLayout = button("Dismiss", "Forget this local request, not a terminal");
    QString checked;
    QPushButton *place = button({}, {}, "space");
    QLabel *title = label({}, "title"), *health = label("Connecting", "mint");
    QPushButton *create = button("+  New tab", "New terminal tab   Ctrl+T");
    QPushButton *split = button("Split", "Add a terminal to this tab   Ctrl+S");
    QPushButton *park = button("Park", "Park the active layout   Ctrl+P");
    QHBoxLayout *strip, *shelf;
    QFrame *parked = frame("sample");
    QStackedWidget *pages = new QStackedWidget;
    QLabel *empty = label("Connecting…", "title");
    QLabel *notice = label({}, "warning"), *epoch = label({}, "code"), *capacity = label({}, "muted");
    QMap<int, Tab *> tabs;
    QJsonObject state, command;
    QString modelOp;
    QString operation() const { return modelOp.isEmpty() ? state["operation"].toString() : modelOp; }
    QScrollArea *railFor(QHBoxLayout *&rail, QVBoxLayout *body) {
        auto *area = new QScrollArea;
        auto *content = new QWidget;
        rail = new QHBoxLayout(content);
        rail->setSpacing(7);
        rail->setContentsMargins(0, 0, 0, 0);
        rail->setSizeConstraint(QLayout::SetMinAndMaxSize);
        area->setWidget(content);
        area->setWidgetResizable(true);
        area->setFrameShape(QFrame::NoFrame);
        area->setVerticalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
        area->setFixedHeight(50);
        area->setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; } QScrollBar:horizontal{height:6px;background:transparent} QScrollBar::handle:horizontal{background:#45685b;border-radius:3px;min-width:24px} QScrollBar::sub-line:horizontal,QScrollBar::add-line:horizontal{width:0}");
        body->addWidget(area);
        return area;
    }
    QScrollArea *tabsRail;
    QLocalSocket *flight = nullptr;
    QTimer echoRefresh;
    bool online = false;
    int commands = 0;
    std::function<void()> changed;

    Space(QString name, QString socket, int number) : code(name), path(socket) {
        place->setCheckable(true);
        place->setText(code + "    Connecting");
        place->setToolTip(QString("Open space   Alt+%1").arg(number));
        auto *body = column(this, 18, 13);
        auto *head = row(body);
        head->addWidget(label("Home   /", "muted"));
        head->addWidget(title);
        head->addStretch();
        head->addWidget(health);
        head->addSpacing(10);
        for (auto *b : {create, split, park}) {
            b->setEnabled(false);
            head->addWidget(b);
        }
        tabsRail = railFor(strip, body);
        strip->addStretch();
        empty->setAlignment(Qt::AlignCenter);
        pages->addWidget(empty);
        body->addWidget(pages, 1);
        railFor(shelf, column(parked, 4, 0));
        shelf->addWidget(label("PARKED", "caption"));
        shelf->addStretch();
        parked->hide();
        body->addWidget(parked);
        auto *foot = row(body);
        foot->addWidget(label("KEEPER", "caption"));
        foot->addWidget(epoch);
        foot->addStretch();
        foot->addWidget(notice);
        foot->addWidget(resumeLayout);
        foot->addWidget(dismissLayout);
        resumeLayout->hide();
        dismissLayout->hide();
        connect(resumeLayout, &QPushButton::clicked, this, [this] {
            if (!idle() || checked != "absent" || !pending.pending()) return;
            command = pending.original();
            checked.clear();
            render();
            poll();
        });
        connect(dismissLayout, &QPushButton::clicked, this, [this] {
            if (!idle() || (checked != "absent" && checked != "stale")) return;
            if (pending.clear()) notice->setText("Request dismissed. No terminal closed.");
            checked.clear();
            render();
        });
        foot->addWidget(capacity);
        connect(create, &QPushButton::clicked, this, [this] { submit({{"op", "new"}}); });
        connect(split, &QPushButton::clicked, this, [this] { submit({{"op", "split"}, {"tab", active()}}); });
        connect(park, &QPushButton::clicked, this, [this] { submit({{"op", "park"}, {"tab", active()}}); });
        // The command reply can precede the PTY output. Coalesce adjacent
        // submits into one extra read, without raising the idle polling rate.
        echoRefresh.setSingleShot(true);
        echoRefresh.setTimerType(Qt::PreciseTimer);
        connect(&echoRefresh, &QTimer::timeout, this, &Space::poll);
        auto *timer = new QTimer(this);
        connect(timer, &QTimer::timeout, this, &Space::poll);
        timer->start(400);
        QTimer::singleShot(0, this, &Space::poll);
    }

    int active() const { return state["active"].toInt(); }
    Tab *current() const { return tabs.value(active()); }
    bool idle() const { return online && command.isEmpty(); }

    void choose(Tab *tab) {
        if (tab == current()) {
            tab->key->setChecked(true);
            tab->resume();
        } else {
            submit({{"op", tab->parked ? "recover" : "select"}, {"tab", tab->id}});
        }
    }

    Tab *addTab(int number) {
        auto *tab = new Tab(number, code == "alpha" && number == 1);
        tabs.insert(number, tab);
        pages->addWidget(tab);
        strip->insertWidget(strip->count() - 1, tab->key);
        connect(tab->key, &QPushButton::clicked, tab, [this, tab] { choose(tab); });
        if (auto *r = tab->review) {
            connect(r->start, &QPushButton::clicked, tab, [this] { submit({{"op", "review"}}); });
            auto decide = [this](QString choice) {
                submit({{"op", "decide"}, {"choice", choice}, {"question", state["question"]},
                        {"fingerprint", state["fingerprint"]}});
            };
            connect(r->deny, &QPushButton::clicked, tab, [decide] { decide("deny"); });
            connect(r->allow, &QPushButton::clicked, tab, [decide] { decide("once"); });
        }
        return tab;
    }

    void addShell(Tab *tab, int id) {
        auto *s = new Shell(id);
        tab->shells.append(s);
        tab->focused = id;
        connect(s->run, &QPushButton::clicked, s, [this, s, tab] {
            if (!idle() || tab != current() || s->line->text().isEmpty()) return;
            const auto text = s->line->text();
            if (text.toUtf8().size() >= 4096 || std::any_of(text.cbegin(), text.cend(), [](QChar c) {
                    return c.category() == QChar::Other_Control;
                })) {
                notice->setText("Use one printable line of at most 4095 bytes.");
                return;
            }
            s->line->clear();
            s->line->setFocus();
            submit({{"op", "run"}, {"tab", tab->id}, {"pane", s->id}, {"text", text}});
        });
    }

    void render() {
        const auto op = operation();
        health->setText(!online ? "Offline" : op == "review" ? "Gents is working…" : op == "decide" ? "Verifying…" : idle() ? "●  Connected" : "Working…");
        const auto name = state.value("name").toString(code);
        title->setText(name);
        const int before = pages->currentIndex();
        const auto token = state.value("epoch").toString();
        epoch->setText(token.left(12));
        epoch->setToolTip(token);
        int count = 0, hidden = 0;
        bool focus = false;
        for (const auto &entry : state.value("tabs").toArray()) {
            const auto data = entry.toObject();
            const int number = data["id"].toInt();
            auto *tab = tabs.value(number);
            if (!tab) tab = addTab(number);
            const auto panes = data["panes"].toArray();
            const auto previous = tab->shells.size();
            for (const auto &item : panes) {
                const auto pane = item.toObject();
                const int id = pane["id"].toInt();
                if (!tab->shell(id)) addShell(tab, id);
                tab->shell(id)->render(pane, idle());
            }
            if (previous != tab->shells.size()) {
                tab->arrange();
                if (number == active()) focus = true;
            }
            count += panes.size();
            if (tab->review) tab->review->render(state, idle() && op.isEmpty());
            if (tab->parked != data["parked"].toBool()) {
                tab->parked = !tab->parked;
                auto *bar = tab->parked ? shelf : strip;
                int position = tab->parked ? 1 : 0;
                for (auto *other : tabs) {
                    if (other->id < number && other->parked == tab->parked) ++position;
                }
                bar->insertWidget(position, tab->key);
                tab->key->show();
            }
            hidden += tab->parked;
            tab->key->setText((tab->parked ? "Recover   " : "") + data["title"].toString());
            tab->key->setChecked(number == active());
            tab->key->setEnabled(idle());
            tab->key->setToolTip(QString("Home / %1 / Tab %2   ·   %3 terminal(s)").arg(name).arg(number).arg(panes.size()));
            tab->highlight();
        }
        parked->setVisible(hidden > 0);
        auto *tab = current();
        empty->setText(!online ? "Space offline" : hidden ? "Recover a parked layout below" : "Open a new terminal tab");
        // QStackedWidget may transiently focus its first child during a switch.
        const int selected = tab ? tab->focused : 0;
        pages->setCurrentWidget(tab ? static_cast<QWidget *>(tab) : static_cast<QWidget *>(empty));
        if (tab && isVisible() && (focus || before != pages->currentIndex())) {
            tab->focused = selected;
            tab->resume();
            QTimer::singleShot(0, tab, [this, tab]{ if (tab == current()) tabsRail->ensureWidgetVisible(tab->key); });
        }
        capacity->setText(QString("%1 live terminal%2").arg(count).arg(count==1 ? "" : "s"));
        const int open = tabs.size() - hidden;
        place->setText(QString("  %1   ·   %2").arg(name, online ? QString::number(open) : "Offline"));
        const bool missing = pending.pending() && checked == "absent";
        const int target = pending.original()["tab"].toInt();
        resumeLayout->setVisible(missing);
        resumeLayout->setEnabled(idle() && (!target || target == active()));
        dismissLayout->setVisible(missing || checked == "stale");
        dismissLayout->setEnabled(idle());
        if (!pending.valid()) notice->setText("New panes paused · Check the desktop request file or other window.");
        else if (missing) notice->setText(target ? QString("Split on tab %1 not found.").arg(target) : "New tab not found.");
        else if (checked == "stale") notice->setText("Keeper changed. Nothing resent.");
        else if (pending.pending() && command.isEmpty()) notice->setText("Unconfirmed · Checking the original request…");
        create->setEnabled(idle() && pending.available() && count < 16);
        park->setEnabled(idle() && tab && !(tab->review && (!op.isEmpty() || state["phase"] == "pending" || state["phase"] == "uncertain")));
        split->setEnabled(idle() && pending.available() && tab && count < 16 && tab->shells.size() < 4);
        changed();
    }

    void submit(QJsonObject request) {
        if (!idle()) return;
        request["space"] = code;
        request["epoch"] = state["epoch"];
        notice->clear();
        const auto op = request.value("op").toString();
        if (op == "new" || op == "split") {
            request["allocation"] = QUuid::createUuid().toString(QUuid::Id128);
            if (!pending.remember(request)) { render(); return; }
            PendingLayout::cut("saved");
        }
        if (op == "review" || op == "decide") {
            if (!operation().isEmpty()) return;
            modelOp = op;
            ++commands;
            render();
            auto *socket = new QLocalSocket(this);
            connect(socket, &QLocalSocket::connected, this, [socket, request] {
                socket->write(QJsonDocument(request).toJson(QJsonDocument::Compact) + '\n');
            });
            auto finish = [this, socket] {
                if (socket->property("done").toBool()) return;
                socket->setProperty("done",true);
                socket->deleteLater();
                const auto result = QJsonDocument::fromJson(socket->readLine()).object()["result"].toString();
                if (result != "ok" && result != "saved") notice->setText("Not confirmed. Inspect before retrying.");
                modelOp.clear();
                poll();
            };
            connect(socket, &QLocalSocket::readyRead, this, [socket, finish]{ if (socket->canReadLine()) finish(); });
            connect(socket, &QLocalSocket::errorOccurred, this, finish);
            connect(socket, &QLocalSocket::disconnected, this, finish);
            QTimer::singleShot(90000, socket, finish);
            socket->connectToServer(path);
            return;
        }
        command = request;
        render();
        poll();
    }

    void poll() {
        if (flight) return;
        const bool action = !command.isEmpty();
        const auto request = action ? command : pending.pending() ? pending.inspection()
                            : QJsonObject{{"op", "state"}, {"space", code}};
        auto *socket = flight = new QLocalSocket(this);
        connect(socket, &QLocalSocket::connected, this, [socket, request] {
            socket->write(QJsonDocument(request).toJson(QJsonDocument::Compact) + '\n');
        });
        auto finish = [this, socket, action, request] {
            if (flight != socket) return;
            flight = nullptr;
            socket->deleteLater();
            // A command queued during a poll already binds the displayed epoch,
            // tab, pane or question. Never render the older poll over that intent.
            if (!action && !command.isEmpty()) { poll(); return; }
            command = {};
            if (action) ++commands;
            const auto reply = socket->canReadLine() ? QJsonDocument::fromJson(socket->readLine()).object() : QJsonObject{};
            const auto result = reply["result"].toString();
            if (action && result != "ok" && result != "saved") {
                notice->setText(result == "blocked" ? "Action blocked" : result == "stale" ? "Target changed" : "Not confirmed. Inspect before retrying.");
            }
            if (reply["space"].toString() != code || !reply["tabs"].isArray() || reply["epoch"].toString().isEmpty()) {
                online = false;
                render();
                return;
            }
            if (!action && state == reply && online) return;
            online = result != "offline" && result != "error" && reply["phase"] != "offline";
            if (pending.pending() && request["allocation"] == pending.original()["allocation"]) {
                const bool same = reply["epoch"] == pending.original()["epoch"];
                if (same && action && (result == "ok" || result == "blocked")) {
                    PendingLayout::cut("received");
                    pending.clear();
                } else if (same && !action && result == "present") {
                    if (pending.clear()) notice->setText("Terminal found · No request repeated.");
                } else if (!action && online) {
                    checked = same ? result : "stale";
                }
            }
            if (!state.isEmpty() && state.value("epoch") != reply["epoch"]) {
                auto old = std::exchange(tabs, {});
                for (auto *tab : old) {
                    delete tab->key;
                    delete tab;
                }
                notice->setText("Keeper changed. Previous inputs detached.");
            }
            state = reply;
            render();
            if (action && request["op"] == "run" && result == "ok" && isVisible()
                    && !qEnvironmentVariableIsSet("GENTRIX_FIXED_POLL"))
                echoRefresh.start(8);
        };
        connect(socket, &QLocalSocket::readyRead, this, [socket, finish] { if (socket->canReadLine()) finish(); });
        connect(socket, &QLocalSocket::errorOccurred, this, finish);
        connect(socket, &QLocalSocket::disconnected, this, finish);
        QTimer::singleShot(action ? 90000 : 6000, socket, finish);
        socket->connectToServer(path);
    }
};

class Desktop : public QWidget {
    std::array<Space *, 3> spaces;
    QStackedWidget *stack = new QStackedWidget;
    QPushButton *agent = button("Gents", "Home / Ridgeline / Review   Ctrl+G", "agent");
    QPushButton *back = button("Back    Alt+Left", "Return to the previous pane");
    QLabel *agentStatus = label("Connecting…", "muted");
    QPointer<Tab> origin;
    int originSpace = 0, originPane = 0;
    const bool observe = qEnvironmentVariableIsSet("GENTRIX_DESKTOP_OBSERVE");
    bool reporting = false;

    Space *here() const { return spaces[stack->currentIndex()]; }

    void shortcut(QString key, std::function<void()> action) {
        auto *binding = new QShortcut(QKeySequence(key), this);
        binding->setAutoRepeat(false);
        connect(binding, &QShortcut::activated, this, std::move(action));
    }

    void visit(int index) {
        auto *tab = spaces[index]->current();
        const int selected = tab ? tab->focused : 0;
        stack->setCurrentIndex(index);
        for (int i = 0; i < 3; ++i) spaces[i]->place->setChecked(i == index);
        if (tab) {
            tab->focused = selected;
            tab->resume();
        }
        refresh();
    }

    void jump() {
        auto *target = spaces[0]->tabs.value(1);
        if (!target) return;
        if (auto *tab = here()->current(); tab && (tab != target || tab->focused != Agent)) {
            origin = tab;
            originSpace = stack->currentIndex();
            originPane = tab->focused;
        }
        target->focused = Agent;
        visit(0);
        spaces[0]->choose(target);
    }

    void goBack() {
        if (!origin) return;
        auto *tab = origin.data();
        origin.clear();
        tab->focused = originPane;
        visit(originSpace);
        here()->choose(tab);
    }

    void refresh() {
        for (auto *space : spaces) {
            auto *tab = space->current();
            if (tab) tab->highlight();
            space->place->setIcon(tab ? tab->map(tab->focused) : QIcon());
        }
        auto *home = spaces[0];
        auto *review = home->tabs.value(1);
        const auto phase = home->state.value("phase").toString();
        const auto op = home->operation();
        const bool pending = phase == "pending" && home->online;
        agent->setText(pending ? "  Gents     1 request" : "  Gents");
        flag(agent, "pending", pending);
        agent->setEnabled(review && (review == home->current() || home->idle()));
        if (review) agent->setIcon(review->map(Agent));
        const auto status = !home->online ? QString("Offline") : op == "review" ? QString("Preparing…") :
                            op == "decide" ? QString("Saving…") : phaseName(phase);
        agentStatus->setText("Ridgeline   ·   " + status);
        back->setVisible(!origin.isNull());
        back->setEnabled(origin && spaces[originSpace]->idle());
        setWindowTitle("Gentrix — " + here()->title->text());
        if (!observe || reporting) return;
        reporting = true;
        // Only on the disposable X seat: publish the displayed reply after the
        // layout settles. Never expose unsent drafts or open a test control port.
        QTimer::singleShot(0, this, [this] {
            reporting = false;
            repaint();
            auto *space = here();
            auto *tab = space->current();
            const auto *s = tab ? tab->shell(tab->focused) : nullptr;
            QJsonObject report{{"state", space->state}, {"pane", tab ? tab->focused : -2},
                               {"line", s && s->line->hasFocus()}, {"online", space->online},
                               {"busy", !space->command.isEmpty()}, {"commands", space->commands},
                               {"notice", space->notice->text()}, {"retry", space->resumeLayout->isVisible()},
                               {"gents", spaces[0]->state.value("phase").toString()},
                               {"gents_op", spaces[0]->operation()}};
            setWindowTitle("Gentrix " + QString::fromUtf8(QJsonDocument(report).toJson(QJsonDocument::Compact)));
        });
    }

public:
    explicit Desktop(const QString &socket)
        : spaces{new Space("alpha", socket, 1), new Space("beta", socket, 2), new Space("gamma", socket, 3)} {
        setObjectName("desk");
        resize(1400, 900);
        auto *body = new QHBoxLayout(this);
        body->setContentsMargins(0, 0, 0, 0);
        body->setSpacing(0);
        auto *rail = frame("rail");
        rail->setFixedWidth(244);
        auto *nav = column(rail, 16, 8);
        auto *brand = row(nav);
        auto *logo = label({});
        logo->setPixmap(mark(true));
        brand->addWidget(logo);
        brand->addWidget(label("Gentrix", "brand"));
        brand->addStretch();
        nav->addSpacing(24);
        nav->addWidget(label("SPACES", "caption"));
        auto *machine = row(nav);
        machine->addWidget(label("Home", "titleSmall"));
        machine->addStretch();
        machine->addWidget(label("Local", "muted"));
        auto *branch = row(nav, 8);
        branch->addSpacing(2);
        auto *guide = frame("rule");
        guide->setFixedWidth(1);
        branch->addWidget(guide);
        auto *places = new QVBoxLayout;
        places->setSpacing(5);
        branch->addLayout(places, 1);
        for (int i = 0; i < 3; ++i) {
            auto *space = spaces[i];
            space->changed = [this] { refresh(); };
            places->addWidget(space->place);
            stack->addWidget(space);
            connect(space->place, &QPushButton::clicked, this, [this, i] { visit(i); });
            shortcut(QString("Alt+%1").arg(i+1), [space] { space->place->click(); });
        }
        nav->addSpacing(24);
        auto *rule = frame("rule");
        rule->setFixedHeight(1);
        nav->addWidget(rule);
        nav->addSpacing(10);
        nav->addWidget(label("AGENTS", "caption"));
        nav->addWidget(agent);
        nav->addWidget(agentStatus);
        nav->addWidget(back);
        nav->addStretch();
        nav->addWidget(label("SHORTCUTS", "caption"));
        for (const auto &[key, text] : {std::pair{"Alt+1–3", "Spaces"}, {"Ctrl+G", "Gents"}, {"Ctrl+Tab", "Next pane"}, {"Ctrl+L", "Command line"}}) {
            auto *hint = row(nav);
            hint->addWidget(label(key, "muted"));
            hint->addStretch();
            hint->addWidget(label(text, "muted"));
        }
        body->addWidget(rail);
        body->addWidget(stack, 1);
        connect(agent, &QPushButton::clicked, this, &Desktop::jump);
        connect(back, &QPushButton::clicked, this, &Desktop::goBack);
        connect(qApp, &QApplication::focusChanged, this, [this](QWidget *, QWidget *next) {
            auto *tab = here()->current();
            if (!next || !tab) return;
            if (tab->review && (next == tab->review || tab->review->isAncestorOf(next))) tab->focused = Agent;
            for (auto *s : tab->shells) if (s->isAncestorOf(next)) tab->focused = s->id;
            refresh();
        });
        shortcut("Ctrl+G", [this] { agent->click(); });
        shortcut("Alt+Left", [this] { back->click(); });
        shortcut("Ctrl+Return", [this] {
            if (here()->resumeLayout->isVisible()) here()->resumeLayout->click();
        });
        shortcut("Ctrl+T", [this] { here()->create->click(); });
        shortcut("Ctrl+S", [this] { here()->split->click(); });
        shortcut("Ctrl+P", [this] { here()->park->click(); });
        shortcut("Ctrl+Shift+P", [this] {
            for (auto *tab : here()->tabs) if (tab->parked) { tab->key->click(); break; }
        });
        for (int i = 1; i <= 4; ++i) shortcut(QString("Ctrl+%1").arg(i), [this, i] {
            if (auto *tab = here()->tabs.value(i); tab && !tab->parked) tab->key->click();
        });
        shortcut("Ctrl+Tab", [this] { if (auto *tab = here()->current()) tab->cycle(); });
        shortcut("Ctrl+L", [this] {
            if (auto *tab = here()->current()) {
                auto *s = tab->shell(tab->focused);
                (s ? s : tab->shells.first())->line->setFocus();
            }
        });
        for (const auto &key : {QString("Ctrl+R"), QString("Ctrl+D")}) shortcut(key, [this, key] {
            if (auto *tab = here()->current(); tab && tab->review) {
                auto *b = key == "Ctrl+R" ? tab->review->start : tab->review->deny;
                if (b->isVisible()) b->click();
            }
        });
        visit(0);
    }
};

int main(int argc, char **argv) {
    if (argc != 2) { qCritical("usage: window SOCKET"); return 2; }
    QApplication app(argc, argv);
    app.setApplicationName("Gentrix");
    app.setStyle("Fusion");
    QFont font = app.font();
    font.setPixelSize(15);
    app.setFont(font);
    app.setStyleSheet(QString::fromUtf8(style));
    Desktop desktop(QString::fromLocal8Bit(argv[1]));
    desktop.show();
    return app.exec();
}

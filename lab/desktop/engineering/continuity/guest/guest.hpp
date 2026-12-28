// Scratch adapter only. One local, read-only observation pane; no foreign windows.
#pragma once

class Guest final : public QFrame {
    const QString node = qEnvironmentVariable("TRIAL_NODE");
    const Array caps{"status", "tools"};
    QLocalSocket *link = nullptr;
    QTimer deadline;
    QString lease, pending;
    struct ParkedNote { QString text; int cursor; };
    std::optional<ParkedNote> saved;
    int seq = 0;
    QLabel *state = label("Not attached", "message", true);
    QLabel *source = label("Gents", "title", true);
    QTableWidget *data = new QTableWidget(0, 2);
    QLineEdit *note = new QLineEdit;
    QPushButton *join, *tools, *refresh;

    void controls() {
        bool ready = link && pending.isEmpty();
        join->setEnabled(pending.isEmpty());
        join->setText(link ? "Detach" : "Attach   Alt+G");
        join->setAccessibleName(link ? "Detach node" : "Attach node");
        tools->setEnabled(ready);
        refresh->setEnabled(ready);
    }
    void drop(QString why) {
        if (!link) return;
        deadline.stop();
        disconnect(link, nullptr, this, nullptr);
        link->abort();
        link->deleteLater();
        link = nullptr;
        lease.clear();
        pending.clear();
        for (auto b : {join, tools, refresh}) b->setDown(false);
        controls();
        state->setText(why + (data->rowCount() ? "   ·   Last reading only" : ""));
        flag(state, "error", true);
        trace("guest detached " + why);
    }
    void send() {
        Object m{{"v", 1}, {"op", pending}};
        if (pending == "attach") {
            m["caps"] = caps;
            m["node"] = node;
        } else {
            m["lease"] = lease;
            m["seq"] = seq;
        }
        link->write(QJsonDocument(m).toJson(QJsonDocument::Compact) + '\n');
        trace("guest request " + pending);
    }
    void request(QString op) {
        if (!isVisible() || !isActiveWindow() || !pending.isEmpty()) return;
        if (op != "attach" && !link) return;
        pending = op;
        deadline.start(2000);
        state->setText("Reading…");
        if (op == "attach") {
            seq = 0;
            link = new QLocalSocket(this);
            link->setReadBufferSize(8193);
            connect(link, &QLocalSocket::connected, this, [this] { send(); });
            connect(link, &QLocalSocket::readyRead, this, [this] { receive(); });
            connect(link, &QLocalSocket::errorOccurred, this, [this] { drop("Provider offline"); });
            connect(link, &QLocalSocket::disconnected, this, [this] { drop("Provider offline"); });
            link->connectToServer(qEnvironmentVariable("TRIAL_GUEST"));
        } else send();
        controls();
    }
    static bool plain(const QJsonValue &value) {
        static const QRegularExpression unsafe("[\\p{Cc}\\p{Cf}]");
        const auto s = value.toString();
        return !s.isEmpty() && s.size() <= 96 && !s.contains(unsafe);
    }
    void receive() {
        if (pending.isEmpty() || link->bytesAvailable() > 8192) return drop("Unexpected reply");
        if (!link->canReadLine()) return;
        auto r = QJsonDocument::fromJson(link->readLine()).object();
        if (r["error"] == "offline") return drop("Node unavailable");
        auto rows = r["rows"].toArray();
        if (r["v"].toInt() != 1 || r["op"] != pending || r["seq"].toInt(-1) != seq ||
            r["node"] != node || r["caps"].toArray() != caps || !plain(r["name"]) ||
            r["lease"].toString().size() != 32 || (seq && r["lease"] != lease) ||
            rows.isEmpty() || rows.size() > 32 || link->bytesAvailable()) return drop("Reply rejected");
        QSet<QString> keys;
        for (const auto &v : rows) {
            auto row = v.toArray();
            if (row.size() != 3 || !plain(row[0]) || !plain(row[1]) || !plain(row[2]) ||
                keys.contains(row[0].toString())) return drop("Invalid reading");
            keys.insert(row[0].toString());
        }
        deadline.stop();
        lease = r["lease"].toString();
        ++seq;
        const auto selected = data->currentItem() ? data->currentItem()->data(Qt::UserRole) : QVariant();
        data->setRowCount(rows.size());
        int current = 0;
        for (int i = 0; i < rows.size(); ++i) {
            auto row = rows.at(i).toArray();
            if (row[0].toString() == selected.toString()) current = i;
            for (int c = 0; c < 2; ++c) {
                auto *item = new QTableWidgetItem(row[c + 1].toString());
                item->setData(Qt::UserRole, row[0].toString());
                data->setItem(i, c, item);
            }
        }
        data->setCurrentCell(current, 0);
        source->setText("Gents   /   " + r["name"].toString());
        state->setText(pending == "tools" ? "Status + tool sets   ·   File mode as configured" : "Status snapshot   ·   Attached");
        flag(state, "error", false);
        trace("guest received " + pending);
        pending.clear();
        controls();
    }
public:
    Guest() {
        setObjectName("panel");
        setMinimumWidth(410);
        deadline.setSingleShot(true);
        deadline.setTimerType(Qt::PreciseTimer);
        connect(&deadline, &QTimer::timeout, this, [this] { drop("Read timed out"); });
        auto *body = box(this, true, 14, 10);
        auto *head = box(nullptr);
        body->addLayout(head);
        head->addWidget(source, 1);
        head->addWidget(label("Read only", "chip"));
        head->addWidget(join = button("", "", [this] { browse(); toggle(); }));
        auto *actions = box(nullptr);
        body->addLayout(actions);
        actions->addWidget(refresh = button("Status", "Read status", [this] { request("status"); }));
        actions->addWidget(tools = button("Tool sets   Alt+T", "Read tool sets", [this] { request("tools"); }));
        actions->addStretch();
        actions->addWidget(label("Alt+V   Browse", "muted"));
        body->addWidget(state);
        data->setAccessibleName("Node readings");
        data->setHorizontalHeaderLabels({"Field or tool set", "Value / file mode"});
        data->horizontalHeader()->setDefaultAlignment(Qt::AlignLeft | Qt::AlignVCenter);
        data->horizontalHeader()->setSectionResizeMode(0, QHeaderView::Stretch);
        data->horizontalHeader()->setSectionResizeMode(1, QHeaderView::ResizeToContents);
        data->verticalHeader()->hide();
        data->verticalHeader()->setDefaultSectionSize(34);
        data->setSelectionMode(QAbstractItemView::SingleSelection);
        data->setSelectionBehavior(QAbstractItemView::SelectRows);
        data->setEditTriggers(QAbstractItemView::NoEditTriggers);
        data->setTabKeyNavigation(false);
        data->setAlternatingRowColors(true);
        data->setShowGrid(false);
        body->addWidget(data, 1);
        body->addWidget(label("LOCAL NOTE    /    ALT+D", "section"));
        note->setAccessibleName("Local note");
        note->setPlaceholderText("Only in this window. Never sent to Gents.");
        body->addWidget(note);
        body->addWidget(label("Not saved when this window closes.", "muted"));
        connect(tools, &QPushButton::pressed, this, [] { trace("guest tools pressed"); });
        controls();
        trace("guest platform " + QGuiApplication::platformName());
    }
    ~Guest() override { drop("Closed"); }
    void toggle() { if (link) drop("Detached"); else request("attach"); }
    void withdraw() { drop("Detached"); }
    void browse() { data->setFocus(); }
    void edit() { note->setFocus(); }
    void inspectTools() { tools->click(); }
    bool focused() const { return isAncestorOf(QApplication::focusWidget()); }
    bool hasNote() const { return !(saved ? saved->text : note->text()).isEmpty(); }
    void park(bool parked) {
        if (parked == saved.has_value()) return;
        if (parked) {
            withdraw();
            // Hidden fields can still answer accessibility queries. Keep the
            // local draft outside the widget until the host confirms recovery.
            saved = ParkedNote{note->text(), note->cursorPosition()};
            note->setReadOnly(true);
            note->setText({});
        } else {
            note->setText(saved->text);
            note->setCursorPosition(saved->cursor);
            note->setReadOnly(false);
            saved.reset();
        }
    }
    void resizeEvent(QResizeEvent *e) override {
        QFrame::resizeEvent(e);
        trace("guest width " + QString::number(width()));
    }
};

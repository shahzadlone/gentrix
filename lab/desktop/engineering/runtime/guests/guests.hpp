#include <QWebEngineProfile>
#include <QWebEngineSettings>
#include <QWebEngineView>
#include <QtWebEngineCore/qtwebenginecoreglobal.h>
#include <xcb/xcb.h>

static constexpr int Browser = -3, Native = -4;

struct GuestPane : QFrame {
    QLabel *status = label("Starting…", "muted");
    QPushButton *focus = button("Focus", "Send the keyboard here");
    QPushButton *restart = button("Restart", "Start a fresh guest without the previous draft", "primary");
    QStackedWidget *stack = new QStackedWidget;
    QLabel *stop = label("", "warning");

    explicit GuestPane(const QString &name) {
        setObjectName("pane");
        auto *box = column(this, 11, 10);
        auto *head = row(box);
        head->addWidget(label(name, "titleSmall"));
        head->addStretch();
        head->addWidget(status);
        head->addWidget(focus);
        head->addWidget(restart);
        focus->setEnabled(false);
        restart->hide();
        stop->setAlignment(Qt::AlignCenter);
        stack->addWidget(stop);
        box->addWidget(stack, 1);
    }

    void live(QWidget *surface, const QString &text) {
        stack->setCurrentWidget(surface);
        status->setText(text);
        focus->setEnabled(true);
    }

    void lost() {
        status->setText("Stopped");
        stop->setText("This pane stopped.\nRestart to open a fresh session.\nUnsaved edits in this pane are lost.");
        stack->setCurrentWidget(stop);
        focus->hide();
        restart->show();
    }

    void starting() {
        stop->clear();
        status->setText("Starting…");
        restart->hide();
        focus->setEnabled(false);
        focus->show();
    }
};

// An opt-in lab layout. The terminal, its writer and its recovery all remain
// owned by the same runtime as for any other tab. No guest gets a service API.
struct Guests : QWidget {
    GuestPane *web = new GuestPane("Chromium"), *gui = new GuestPane("Gents Desktop");
    QWebEngineView *view = nullptr;
    QProcess manager;
    QWindow *seat = QWindow::fromWinId(qEnvironmentVariableIntValue("GUEST_XID"));
    QWidget *container;
    std::function<void()> changed;
    bool nativeFocus = false;

    Guests() {
        if (!seat || !qApp->nativeInterface<QNativeInterface::QX11Application>())
            qFatal("Requires the isolated X11 seat");
        auto *line = new QHBoxLayout(this);
        line->setContentsMargins(0, 0, 0, 0);
        line->setSpacing(12);
        line->addWidget(web, 4);
        line->addWidget(gui, 5);
        web->setMinimumWidth(420);
        container = QWidget::createWindowContainer(seat);
        container->setMinimumSize(640, 720);
        container->setAccessibleName("Gents Desktop (private seat)");
        gui->stack->addWidget(container);
        manager.setProcessChannelMode(QProcess::ForwardedErrorChannel);
        connect(&manager, &QProcess::readyReadStandardOutput, this, [this] {
            if (manager.canReadLine() && manager.readLine() == "mapped\n") {
                gui->live(container, "Private seat");
                changed();
            }
        });
        auto stopped = [this] {
            release();
            gui->lost();
            changed();
        };
        connect(&manager, &QProcess::finished, this, stopped);
        connect(&manager, &QProcess::errorOccurred, this, [stopped](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart) stopped();
        });
        connect(web->restart, &QPushButton::clicked, this, &Guests::startWeb);
        connect(gui->restart, &QPushButton::clicked, this, &Guests::startNative);
        connect(web->focus, &QPushButton::clicked, this, [this] { take(Browser); });
        connect(gui->focus, &QPushButton::clicked, this, [this] { take(Native); });
        qApp->installEventFilter(this);
    }

    ~Guests() override {
        qApp->removeEventFilter(this);
        manager.disconnect(this);
        manager.closeWriteChannel();
        if (manager.state() != QProcess::NotRunning && !manager.waitForFinished(4500)) {
            manager.kill();
            manager.waitForFinished();
        }
    }

    void showEvent(QShowEvent *) override {
        if (!view) {
            startWeb();
            startNative();
        }
    }

    void resizeEvent(QResizeEvent *) override {
        if (changed) changed();
    }

    void hideEvent(QHideEvent *) override { release(); }

    void startWeb() {
        web->starting();
        delete view;
        view = new QWebEngineView(web->stack);
        // Keep WebEngine's surface from replacing the desktop XID on first show.
        view->setAttribute(Qt::WA_DontCreateNativeAncestors);
        view->setAttribute(Qt::WA_NativeWindow);
        view->setContextMenuPolicy(Qt::NoContextMenu);
        if (!view->page()->profile()->isOffTheRecord()) qFatal("Expected a private profile");
        view->settings()->setAttribute(QWebEngineSettings::JavascriptCanOpenWindows, false);
        view->settings()->setAttribute(QWebEngineSettings::FocusOnNavigationEnabled, false);
        web->stack->addWidget(view);
        connect(view, &QWebEngineView::loadFinished, this, [this](bool ok) {
            if (ok) web->live(view, "Local site");
            else web->lost();
            changed();
        });
        connect(view, &QWebEngineView::titleChanged, this, [this] { changed(); });
        connect(view, &QWebEngineView::renderProcessTerminated, this, [this] {
            web->lost();
            changed();
        });
        view->load(QUrl(qEnvironmentVariable("GUEST_PAGE")));
        changed();
    }

    void startNative() {
        gui->starting();
        manager.start(qEnvironmentVariable("GUEST_PYTHON"), {"-B", qEnvironmentVariable("GUEST_MANAGER")});
        changed();
    }

    static void direct(WId id) {
        auto *connection = qApp->nativeInterface<QNativeInterface::QX11Application>()->connection();
        xcb_set_input_focus(connection, XCB_INPUT_FOCUS_PARENT, id, XCB_CURRENT_TIME);
        xcb_flush(connection);
    }

    void release() {
        if (std::exchange(nativeFocus, false)) direct(window()->winId());
    }

    // Xephyr is an X client, not a Qt focus proxy. A click back in the host
    // must also return the X keyboard, even with no window manager on Xvfb.
    bool eventFilter(QObject *target, QEvent *event) override {
        if (nativeFocus && event->type() == QEvent::MouseButtonPress && target->isWidgetType()) release();
        return false;
    }

    void take(int pane) {
        auto *guest = pane == Native ? gui : web;
        if (guest->restart->isVisible()) { guest->restart->setFocus(); return; }
        if (!guest->focus->isEnabled()) return;
        if (pane == Browser) {
            release();
            view->setFocus();
        } else {
            gui->focus->setFocus();
            nativeFocus = true;
            direct(seat->winId());
        }
    }

    // Disposable-seat observer only. Never read either guest's form values.
    QJsonObject report(QWidget *line) const {
        auto rect = [](QWidget *widget) {
            if (!widget || !widget->isVisible()) return QJsonArray{};
            const auto p = widget->mapToGlobal(QPoint(0, 0));
            return QJsonArray{p.x(), p.y(), widget->width(), widget->height()};
        };
        return {{"browser", rect(view)}, {"native", rect(container)}, {"line", rect(line)},
                {"focus_native", rect(gui->focus)}, {"focus_browser", rect(web->focus)},
                {"restart_browser", rect(web->restart)}, {"restart_native", rect(gui->restart)},
                {"renderer", view ? view->page()->renderProcessPid() : 0},
                {"viewport", view ? view->title() : QString()}, {"manager", manager.processId()},
                {"engine", qWebEngineVersion()}, {"chromium", qWebEngineChromiumVersion()}};
    }
};

#include "colors.h"
#include "announce.h"
#include "desk.h"
#include "list_activation.h"
#include "terminal_controls.h"
#include "sizing.h"
#include "typography.h"

#include <QCheckBox>
#include <QDialog>
#include <QEvent>
#include <QFontInfo>
#include <QFontMetricsF>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QListWidget>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QScrollBar>
#include <QSignalBlocker>
#include <QSocketNotifier>
#include <QSpinBox>
#include <QVBoxLayout>
#include <QtEndian>
#include <cerrno>
#include <sys/socket.h>
#include <unistd.h>
#include <utility>

namespace {

constexpr int MaxColumns = 512, MaxRows = 256, MaxCells = 48000;
constexpr qsizetype MaxReply = 1024;

bool supported(QSize size)
{
    return !size.isEmpty() && size.width() <= MaxColumns && size.height() <= MaxRows
           && size.width() * size.height() <= MaxCells;
}

QSize boundedGrid(QSize cells)
{
    const int cols = qBound(1, cells.width(), MaxColumns);
    return {cols, qBound(1, cells.height(), qMin(MaxRows, MaxCells / cols))};
}

QString dimensions(QSize size)
{
    return QString("%1 × %2").arg(size.width()).arg(size.height());
}

bool decimal(const QString &text)
{
    bool ok;
    const auto value = text.toULongLong(&ok);
    return ok && QString::number(value) == text;
}

} // namespace

// A one-shot proposal, never a subscription to spectator geometry. Only
// the window already holding the size channel may issue the resize.
class SizeControl::ViewerFit final : public QDialog {
public:
    explicit ViewerFit(SizeControl *control)
        : QDialog(control->dialog), owner(control), generation(owner->generation), grid(owner->confirmed),
          target(terminalControlScope(owner->view)["target"].toObject()), local(capacity()), viewers(viewerCapacities(target))
    {
        setAttribute(Qt::WA_DeleteOnClose);
        setAttribute(Qt::WA_WindowPropagation);
        setObjectName("viewerFit");
        setWindowTitle("Fit selected viewers · Local");
        resize(510, 385);
        auto *box = new QVBoxLayout(this);
        auto note = [box](const QString &text) {
            auto *label = new QLabel(text);
            label->setWordWrap(true);
            label->setTextFormat(Qt::PlainText);
            box->addWidget(label);
            return label;
        };
        note("Pane " + owner->pane + "\nCurrent grid " + dimensions(grid) + " · This view fits about " + dimensions(local));
        note("Choose live read-only windows in this app. Minimized, offline and Review windows are excluded. "
             "Use the fewest columns and rows across this view and the checked viewers.");
        rows->setObjectName("fitParticipants");
        rows->setAccessibleName("Participating viewers and estimated columns by rows");
        rows->setSelectionMode(QAbstractItemView::NoSelection);
        box->addWidget(rows, 1);
        for (auto it = viewers.cbegin(); it != viewers.cend(); ++it) {
            auto *row = new QListWidgetItem(QString("Viewer %1 · %2").arg(it.key()).arg(dimensions(it.value())), rows);
            row->setData(Qt::UserRole, it.key());
            row->setCheckState(Qt::Unchecked);
        }
        preview = note({});
        preview->setObjectName("viewerFitPreview");
        note("This resizes the terminal for everyone once. Later viewer changes do not resize it or grant control.");
        auto *bar = new QHBoxLayout;
        bar->addStretch();
        auto *cancel = new QPushButton("Cancel");
        cancel->setDefault(true);
        bar->addWidget(cancel);
        apply->setObjectName("applyViewerFit");
        apply->setAutoDefault(false);
        bar->addWidget(apply);
        box->addLayout(bar);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(rows, &QListWidget::itemChanged, this, [this] { project(); });
        activation.bind(apply, [this] { confirm(); });
        project();
        open();
        if (rows->count()) {
            rows->setCurrentRow(0);
            rows->setFocus();
        }
    }

private:
    QSize capacity() const
    {
        return textCapacity(*owner->screen, owner->screen->font());
    }

    void project()
    {
        activation.cancel();
        auto cells = local;
        selected.clear();
        for (int i = 0; i < rows->count(); ++i) {
            auto *row = rows->item(i);
            if (row->checkState() != Qt::Checked) continue;
            const auto id = row->data(Qt::UserRole).toULongLong();
            selected << id;
            cells = cells.boundedTo(viewers.value(id));
        }
        proposed = boundedGrid(cells);
        QString text;
        if (viewers.isEmpty()) text = "No eligible viewers. Open a live reader with View in new window.";
        else if (selected.isEmpty()) text = "Check at least one viewer. Space toggles the focused row.";
        else if (cells.isEmpty()) text = "Enlarge this pane to fit at least one cell.";
        else {
            text = QString("%1 selected · Shared grid %2").arg(selected.size()).arg(dimensions(proposed));
            if (proposed != cells) text += " · Limited by terminal capacity";
            if (proposed == grid) text += " · Already fits";
        }
        preview->setText(text);
        apply->setAccessibleDescription(text);
        apply->setEnabled(!selected.isEmpty() && !cells.isEmpty() && proposed != grid);
        announce(preview, text);
    }

    bool current() const
    {
        if (!owner->canFitViewers() || owner->generation != generation || owner->confirmed != grid ||
            capacity() != local || terminalControlScope(owner->view)["target"] != target) return false;
        const auto live = viewerCapacities(target);
        for (const auto id : selected)
            if (live.value(id) != viewers.value(id)) return false;
        return true;
    }

    void confirm()
    {
        if (!current()) {
            rows->setEnabled(false);
            apply->setEnabled(false);
            preview->setText("A selected view or size control changed. Close and review again. No resize sent.");
            announce(preview, preview->text());
            return;
        }
        if (!acceptLayer(this, owner->dialog) || !current()) return;
        owner->choose(proposed);
        owner->submit(proposed);
    }

    SizeControl *const owner;
    const QString generation;
    const QSize grid;
    const QJsonObject target;
    const QSize local;
    const QMap<quint64, QSize> viewers;
    QList<quint64> selected;
    QSize proposed;
    ButtonActivation activation{this};
    QListWidget *rows = new QListWidget;
    QPushButton *apply = new QPushButton("Apply resize");
    QLabel *preview;
};

bool SizeControl::canFitViewers() const
{
    return available() && controlling() && !held && pending == Pending::None && grid == confirmed &&
           !follow->isChecked() && screen->isVisible() && !screen->window()->isMinimized();
}

SizeControl::SizeControl(QPlainTextEdit *screen, const QString &pane, bool observer)
    : QToolButton(screen->parentWidget()), screen(screen), pane(pane), observer(observer)
{
    setObjectName("sizeControl");
    deskStyle(this, R"(
        QToolButton#sizeControl { padding: 4px; border: 1px solid palette(mid); border-radius: 4px; }
        QToolButton#sizeControl:focus, QToolButton#sizeControl:hover { border-color: palette(bright-text); }
    )");
    // A receipt or a new grid must not move a divider.
    setText("888×888 · Own");
    setFixedWidth(sizeHint().width());
    connect(this, &QToolButton::clicked, this, &SizeControl::openDialog);
    refresh();
}

SizeControl::~SizeControl()
{
    stop();
}

bool SizeControl::available() const
{
    return view && !observer && supported(grid)
           && (mode == GX_IDLE || mode == GX_WRITER || mode == GX_RELEASED);
}

void SizeControl::project(GxView *source, const GxFrame &frame, bool review)
{
    const QSize next(frame.cols, int(frame.count));
    if (source == view && mode == frame.state && held == review && next == grid)
        return;
    const bool firstGrid = !supported(grid) && supported(next);
    const bool replaced = source != view;
    view = source;
    mode = frame.state;
    held = review;
    if (held)
        queued = {};
    grid = next;
    if (dialog && firstGrid)
        choose(grid);
    if (controlling() && (replaced || !available())) {
        lost();
        return;
    }
    refresh();
}

void SizeControl::setType(const QFont &type, int padding)
{
    profileType = type;
    profilePadding = padding;
    applyText(localPixels);
}

void SizeControl::stepText(int steps)
{
    const int current = QFontInfo(screen->font()).pixelSize();
    const int next = qBound(8, current + steps, 64);
    if (next != current) applyText(next);
}

void SizeControl::applyText(int pixels)
{
    localPixels = pixels;
    auto next = profileType;
    if (pixels) next.setPixelSize(pixels);
    const auto margin = screen->document()->documentMargin();
    const bool fontChanged = next != screen->font();
    if (fontChanged || margin != profilePadding) {
        // No wrap: the vertical scroll value is a row, not a pixel count.
        // Keep the left edge of the text in view unless following the caret.
        auto *horizontal = screen->horizontalScrollBar();
        const auto left = horizontal->value(), top = screen->verticalScrollBar()->value();
        const bool following = (!held || screen->textCursor().hasSelection()) &&
                               screen->viewport()->rect().contains(screen->cursorRect().center());
        const auto advance = [this] { return QFontMetricsF(screen->font(), screen->viewport()).horizontalAdvance('M'); };
        const auto unit = left && !following && fontChanged ? advance() : 0;
        if (margin != profilePadding) screen->document()->setDocumentMargin(profilePadding);
        if (fontChanged) screen->setFont(next);
        // QPlainTextEdit lays out long blocks lazily. Measure the new caret
        // before clamping a scroll offset against the new horizontal range.
        const auto cursor = screen->cursorRect();
        if (following) {
            if (!screen->viewport()->rect().contains(cursor.center()))
                screen->ensureCursorVisible();
            const int overflow = screen->cursorRect().left() + screen->fontMetrics().horizontalAdvance('M') -
                                 screen->viewport()->width();
            if (overflow > 0) horizontal->setValue(horizontal->value() + overflow);
        } else {
            screen->verticalScrollBar()->setValue(top);
            const auto content = left - margin;
            horizontal->setValue(left ? qRound(profilePadding + (unit > 0 ? content * advance() / unit : content)) : 0);
        }
    }
    if (textSize) {
        const QSignalBlocker guard(textSize);
        textSize->setValue(QFontInfo(next).pixelSize());
        resetText->setText(QString("Use profile (%1 px)").arg(QFontInfo(profileType).pixelSize()));
        resetText->setEnabled(localPixels != 0);
        if (dialog->isVisible()) updateTextFit();
    }
}

void SizeControl::displayGrid(QSize size)
{
    displayed = size;
    if (dialog && dialog->isVisible()) updateTextFit();
}

bool SizeControl::eventFilter(QObject *watched, QEvent *event)
{
    if (event->type() == QEvent::Resize && dialog && dialog->isVisible() && watched == screen->viewport())
        updateTextFit();
    return QToolButton::eventFilter(watched, event);
}

void SizeControl::updateTextFit()
{
    activation->cancel();
    // Measure candidates off-screen. Changing the actual font during the
    // search would move the scroll anchor and could change the viewport.
    int low = textSize->minimum(), high = textSize->maximum();
    fitPixels = 0;
    auto font = profileType;
    if (!displayed.isEmpty()) {
        while (low <= high) {
            const int pixels = (low + high) / 2;
            font.setPixelSize(pixels);
            const auto cells = textCapacity(*screen, font);
            if (cells.width() >= displayed.width() && cells.height() >= displayed.height()) {
                fitPixels = pixels;
                low = pixels + 1;
            } else {
                high = pixels - 1;
            }
        }
    }
    fitText->setEnabled(fitPixels > 0);
    QString hint = "Waiting for a displayed grid.";
    if (!displayed.isEmpty()) {
        hint = "Displayed " + dimensions(displayed) + (fitPixels ? QString(" · Estimated fit: %1 px.").arg(fitPixels)
                                                               : " · Too small to fit at 8 px. Enlarge the pane.");
    }
    textHint->setText(hint + " Text changes only this view, not the shared grid.");
    fitText->setAccessibleDescription(textHint->text());
}

void SizeControl::openDialog()
{
    if (!dialog)
        createDialog();
    if (supported(grid))
        choose(pending == Pending::Resize ? requested : confirmed.isValid() ? confirmed : grid);
    refresh();
    updateTextFit();
    closeButton->setFocus();
    dialog->open();
}

void SizeControl::createDialog()
{
    dialog = new QDialog(this);
    activation = new ButtonActivation(dialog);
    activation->setParent(dialog);
    dialog->setAttribute(Qt::WA_WindowPropagation);
    dialog->setObjectName("sizeDialog");
    dialog->setWindowTitle("Terminal size");
    deskStyle(dialog, R"(
        QLabel#sizeActual { font-weight: 600; color: palette(link); }
        QLabel#sizeHint { color: palette(light); }
        QSpinBox { padding: 6px; background: palette(base); border: 1px solid palette(mid); border-radius: 4px; }
        QSpinBox:focus { border-color: palette(bright-text); }
        QSpinBox:disabled, QCheckBox:disabled { color: palette(shadow); }
        QCheckBox:focus { outline: 1px solid palette(bright-text); }
        QCheckBox::indicator { width: 15px; height: 15px; background: palette(base); border: 1px solid palette(light); }
        QCheckBox::indicator:checked { background: palette(bright-text); border: 3px double palette(base); }
        QPushButton#sizeApply:enabled { background: palette(alternate-base); color: palette(link); }
    )");
    auto *box = new QVBoxLayout(dialog);
    box->setSpacing(12);
    auto label = [box](const QString &text) {
        auto *widget = new QLabel(text);
        widget->setTextFormat(Qt::PlainText);
        widget->setWordWrap(true);
        box->addWidget(widget);
        return widget;
    };
    auto button = [](const QString &name, const QString &text) {
        auto *widget = new QPushButton(text);
        widget->setObjectName(name);
        widget->setAutoDefault(false);
        return widget;
    };
    label("Pane " + pane);
    auto *local = new QHBoxLayout;
    auto *caption = new QLabel("Text in this &view");
    textSize = new QSpinBox;
    textSize->setObjectName("viewTextSize");
    textSize->setRange(8, 64);
    textSize->setSuffix(" px");
    textSize->setKeyboardTracking(false);
    caption->setBuddy(textSize);
    resetText = button("resetViewText", {});
    local->addWidget(caption);
    local->addWidget(textSize, 1);
    fitText = button("fitViewText", "Fit text");
    local->addWidget(fitText);
    local->addWidget(resetText);
    box->addLayout(local);
    textHint = label({});
    textHint->setObjectName("viewTextHint");
    screen->viewport()->installEventFilter(this);
    activation->bind(fitText, [this] { applyText(fitPixels); });
    applyText(localPixels);
    connect(textSize, &QSpinBox::valueChanged, this, &SizeControl::applyText);
    activation->bind(resetText, [this] { applyText(0); });
    actual = label({});
    actual->setObjectName("sizeActual");
    label("One view can control the terminal size for everyone. Taking control does not resize the terminal "
          "or change who can type. Closing this dialog keeps control here.");
    auto *ownership = new QHBoxLayout;
    request = button("sizeRequest", "Control size here");
    release = button("sizeRelease", "Release control");
    ownership->addWidget(request);
    ownership->addWidget(release);
    fitViewers = button("sizeFitViewers", "Fit viewers…");
    fitViewers->setToolTip("Control size here and turn off automatic divider fitting to review a one-time shared size.");
    ownership->addWidget(fitViewers);
    ownership->addStretch();
    box->addLayout(ownership);
    auto *choice = new QHBoxLayout;
    auto field = [choice](const QString &name, const QString &text, int max) {
        auto *input = new QSpinBox;
        input->setObjectName(name);
        input->setRange(1, max);
        input->setAccessibleName(text);
        auto *caption = new QLabel(text);
        caption->setBuddy(input);
        choice->addWidget(caption);
        choice->addWidget(input, 1);
        return input;
    };
    columns = field("sizeColumns", "Columns", MaxColumns);
    rows = field("sizeRows", "Rows", MaxRows);
    fit = button("sizeFit", "Fit pane");
    choice->addWidget(fit);
    box->addLayout(choice);
    hint = label({});
    hint->setObjectName("sizeHint");
    follow = new QCheckBox("Fit automatically after each committed divider move");
    follow->setObjectName("sizeFollow");
    box->addWidget(follow);
    status = label({});
    status->setObjectName("sizeStatus");
    status->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
    box->addStretch();
    auto *buttons = new QHBoxLayout;
    buttons->addStretch();
    apply = button("sizeApply", "Apply resize");
    closeButton = button("sizeClose", "Close");
    closeButton->setDefault(true);
    buttons->addWidget(apply);
    buttons->addWidget(closeButton);
    box->addLayout(buttons);
    dialog->resize(520, 490);

    activation->bind(request, [this] { requestControl(); });
    activation->bind(release, [this] { submit({0, 0}); });
    connect(columns, &QSpinBox::valueChanged, this, &SizeControl::updateChoice);
    connect(rows, &QSpinBox::valueChanged, this, &SizeControl::updateChoice);
    activation->bind(fit, [this] { choose(estimate()); });
    activation->bind(fitViewers, [this] {
        if (canFitViewers()) new ViewerFit(this);
    });
    activation->bind(apply, [this] { submit({columns->value(), rows->value()}); });
    connect(follow, &QCheckBox::clicked, this, &SizeControl::refresh);
    connect(closeButton, &QPushButton::clicked, dialog, &QDialog::accept);
}

void SizeControl::refresh()
{
    const bool busy = pending != Pending::None;
    const bool autoFit = controlling() && follow->isChecked();
    const QString size = grid.isEmpty() ? QString("Size") : QString("%1×%2").arg(grid.width()).arg(grid.height());
    setText(size + (busy ? " …" : warning ? " !" : autoFit ? " · Fit" : controlling() ? " · Own" : ""));
    QString title = grid.isEmpty() ? QString("Terminal size unavailable")
                                  : QString("Terminal size · %1 columns by %2 rows").arg(grid.width()).arg(grid.height());
    if (busy)
        title += " · Pending";
    else if (controlling())
        title += " · Controlled here";
    QString detail;
    if (mode == GX_FINISHED)
        detail = "Job finished. Size control unavailable.";
    else if (mode == GX_ERROR)
        detail = "View disconnected. Size control unavailable.";
    else if (observer || mode == GX_VIEW)
        detail = "Observer view. Size control unavailable.";
    else if (!view || !mode || grid.isEmpty())
        detail = "Waiting for a verified terminal grid.";
    else if (!available())
        detail = "Size control unsupported for this grid.";
    else if (held)
        detail = "Exit Review to change the terminal size.";
    if (!message.isEmpty()) {
        if (!detail.isEmpty())
            detail += '\n';
        detail += message;
    }
    if (detail.isEmpty())
        detail = "Size control not requested.";
    if (autoFit && !held)
        detail += " Divider fitting on.";
    setAccessibleName(title);
    setAccessibleDescription(detail);
    setToolTip((title + '\n' + detail).toHtmlEscaped());
    if (!dialog)
        return;
    const QString label = mode == GX_ERROR || !mode ? "Last grid" : held ? "Live grid" : "Current grid";
    actual->setText(grid.isEmpty() ? "No verified grid" : label + " · " + dimensions(grid));
    status->setText(detail);
    const bool editable = available() && !held && !busy;
    request->setEnabled(editable && !controlling());
    release->setEnabled(controlling() && !busy);
    columns->setEnabled(editable);
    rows->setEnabled(editable);
    fit->setEnabled(editable && screen->viewport()->isVisible());
    follow->setEnabled(editable && controlling());
    fitViewers->setEnabled(canFitViewers());
    updateChoice();
}

void SizeControl::updateChoice()
{
    activation->cancel();
    const QSize choice(columns->value(), rows->value());
    const bool valid = supported(choice);
    hint->setText(valid ? "Fit pane estimates the visible grid. Review the numbers before applying."
                        : "Choose a smaller grid. The limit is 48,000 cells.");
    apply->setEnabled(valid && available() && !held && controlling() && pending == Pending::None
                      && choice != confirmed);
}

void SizeControl::choose(QSize size)
{
    columns->setValue(size.width());
    rows->setValue(size.height());
}

QSize SizeControl::estimate() const
{
    return boundedGrid(textCapacity(*screen, screen->font()));
}

bool SizeControl::canFitDivider() const
{
    return controlling() && follow->isChecked() && available() && !held && screen->viewport()->isVisible() &&
           !screen->viewport()->size().isEmpty() && !screen->window()->isMinimized();
}

QJsonObject SizeControl::localStatus() const
{
    const auto dimensions = [](QSize size) {
        return QJsonObject{{"cols", size.width()}, {"rows", size.height()}};
    };
    const auto phase = pending == Pending::Grant ? "requesting" : pending == Pending::Resize ? "resizing" :
                       pending == Pending::Release ? "releasing" : controlling() ? "controlled" : "none";
    const auto fitting = !controlling() || !follow->isChecked() ? "off" : canFitDivider() ? "ready" : "paused";
    // Neither a request nor a resize receipt proves a new frame arrived.
    return {{"sizeChannelHere", controlling()}, {"sizeActivity", phase}, {"dividerFit", fitting},
            {"displayedGrid", dimensions(displayed)}, {"receivedGrid", dimensions(grid)}};
}

void SizeControl::commitDivider()
{
    if (!canFitDivider()) return;
    // Fast keyboard steps can outrun a receipt. Keep only the latest committed
    // geometry; never read a later (possibly still dragging) preview in receive.
    if (pending == Pending::Resize)
        queued = estimate();
    else
        submit(estimate());
}

void SizeControl::requestControl()
{
    if (controlling() || !available() || held)
        return;
    fd = gx_size_control(view);
    warning = fd < 0;
    if (warning) {
        message = "Size control unavailable. No resize sent.";
    } else {
        pending = Pending::Grant;
        message = "Requesting size control…";
        watch = new QSocketNotifier(fd, QSocketNotifier::Read, this);
        connect(watch, &QSocketNotifier::activated, this, &SizeControl::receive);
    }
    refresh();
}

void SizeControl::submit(QSize size)
{
    if (!controlling() || pending != Pending::None)
        return;
    if (size.isNull()) {
        pending = Pending::Release;
        follow->setChecked(false);
        message = "Releasing size control…";
    } else {
        if (!available() || held || !supported(size) || size == confirmed)
            return;
        pending = Pending::Resize;
        requested = size;
        message = "Applying resize · " + dimensions(size) + "…";
    }
    char bytes[4];
    qToBigEndian<quint16>(size.width(), bytes);
    qToBigEndian<quint16>(size.height(), bytes + 2);
    if (::send(fd, bytes, sizeof bytes, MSG_NOSIGNAL) != sizeof bytes) {
        lost();
        return;
    }
    refresh();
}

void SizeControl::receive()
{
    char bytes[MaxReply];
    for (;;) {
        const auto n = ::read(fd, bytes, MaxReply - line.size());
        if (n < 0 && errno == EINTR)
            continue;
        if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK))
            return;
        if (n <= 0) {
            lost();
            return;
        }
        line.append(bytes, n);
        const auto end = line.indexOf('\n');
        if (end < 0 && line.size() < MaxReply)
            continue;
        if (end != line.size() - 1) {
            lost();
            return;
        }
        break;
    }
    const auto reply = QJsonDocument::fromJson(line).object();
    line.clear();
    const QSize size(reply["cols"].toInt(), reply["rows"].toInt());
    if (reply.size() == 1 && reply["refused"].isString()) {
        const QString action = pending == Pending::Resize ? "Resize" :
                               pending == Pending::Release ? "Size release" : "Size control";
        message = action + " refused: " + reply["refused"].toString();
        warning = true;
        stop();
    } else if (pending == Pending::Grant && reply.size() == 3 && decimal(reply["granted"].toString())
               && supported(size)) {
        generation = reply["granted"].toString();
        confirmed = size;
        message = "Size control granted · " + dimensions(size) + ". No resize sent.";
    } else if (pending == Pending::Resize && reply.size() == 4 && reply["applied"].toString() == generation
               && size == requested && decimal(reply["frame"].toString())) {
        confirmed = size;
        message = "Resize applied · " + dimensions(size) + " · frame " + reply["frame"].toString();
    } else if (pending == Pending::Release && reply.size() == 1 && reply["released"].toString() == generation) {
        message = "Size control released.";
        stop();
    } else {
        lost();
        return;
    }
    pending = Pending::None;
    const auto latest = std::exchange(queued, QSize());
    if (latest.isValid() && latest != confirmed && controlling() && follow->isChecked()
        && !held && screen->isVisible() && !screen->window()->isMinimized()) {
        submit(latest);
        return;
    }
    refresh();
}

void SizeControl::lost()
{
    warning = true;
    message = pending == Pending::Resize ? "Resize result unknown. Nothing retried." :
              pending == Pending::Release ? "Size release result unknown. Nothing retried." :
              pending == Pending::Grant ? "Size request result unknown. Nothing retried." :
              "Size control connection lost.";
    stop();
    refresh();
}

void SizeControl::stop()
{
    if (!controlling())
        return;
    watch->setEnabled(false);
    watch->deleteLater();
    ::close(std::exchange(fd, -1));
    pending = Pending::None;
    line.clear();
    generation.clear();
    confirmed = queued = {};
    follow->setChecked(false);
}

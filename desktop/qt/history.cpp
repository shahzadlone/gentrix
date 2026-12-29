#include "history.h"

#include <QApplication>
#include <QClipboard>
#include <QDialog>
#include <QDialogButtonBox>
#include <QLabel>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QVBoxLayout>
#include <QJsonDocument>
#include <QSocketNotifier>
#include <cerrno>
#include <unistd.h>
#include <utility>

HistoryRead *HistoryRead::start(QObject *parent, GxView *view, quint64 frame, uint8_t scope)
{
    const int fd = gx_history(view, frame, scope);
    return fd < 0 ? nullptr : new HistoryRead(parent, fd, scope == GX_HISTORY ? Kind::History : Kind::Marked);
}

void HistoryRead::inspectLink(QWidget *parent, GxView *view, quint64 frame, int row, int column)
{
    auto *dialog = new QDialog(parent);
    dialog->setObjectName("linkReview");
    dialog->setWindowTitle("Inspect terminal link");
    dialog->setAttribute(Qt::WA_WindowPropagation);
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->resize(580, 260);
    auto *box = new QVBoxLayout(dialog);
    box->addWidget(new QLabel(QString("Frame %1 · %2 · Column %3")
        .arg(frame).arg(row < 0 ? QString("History row %1").arg(row) : QString("Screen row %1").arg(row + 1)).arg(column + 1)));
    auto *warning = new QLabel("The program controls this address. It may differ from the displayed text or contain private data. Nothing opens automatically.");
    warning->setWordWrap(true);
    box->addWidget(warning);
    auto *address = new QPlainTextEdit;
    address->setObjectName("linkAddress");
    address->setAccessibleName("Untrusted OSC 8 destination");
    address->setReadOnly(true);
    address->setTabChangesFocus(true);
    address->setLayoutDirection(Qt::LeftToRight);
    address->setWordWrapMode(QTextOption::WrapAnywhere);
    box->addWidget(address);
    auto *status = new QLabel;
    status->setObjectName("linkStatus");
    status->setWordWrap(true);
    box->addWidget(status);
    auto *buttons = new QDialogButtonBox(QDialogButtonBox::Close);
    auto *copy = buttons->addButton("Copy address", QDialogButtonBox::ActionRole);
    copy->setObjectName("copyLink");
    copy->setEnabled(false);
    copy->setAutoDefault(false);
    buttons->button(QDialogButtonBox::Close)->setDefault(true);
    box->addWidget(buttons);
    connect(buttons, &QDialogButtonBox::rejected, dialog, &QDialog::reject);
    const int fd = gx_link(view, frame, row, column);
    if (fd < 0) {
        status->setText("Link unavailable");
    } else {
        status->setText("Checking the original cell…");
        auto *request = new HistoryRead(dialog, fd, Kind::Link);
        connect(request, &HistoryRead::finished, dialog,
                [dialog, address, copy, status](const QJsonArray &data, const QString &message, bool ok) {
            status->setText(message);
            if (!ok) return;
            const auto uri = data.first().toString();
            address->setPlainText(uri);
            copy->setEnabled(true);
            connect(copy, &QPushButton::clicked, dialog, [uri, status] {
                QApplication::clipboard()->setText(uri);
                status->setText("Address copied · Not opened");
            });
        });
    }
    dialog->open();
}

HistoryRead::HistoryRead(QObject *parent, int fd, Kind kind)
    : QObject(parent), kind(kind), fd(fd), notifier(new QSocketNotifier(fd, QSocketNotifier::Read, this))
{
    connect(notifier, &QSocketNotifier::activated, this, &HistoryRead::receive);
}

HistoryRead::~HistoryRead()
{
    notifier->setEnabled(false);
    ::close(fd);
}

void HistoryRead::receive()
{
    char bytes[32768];
    for (;;) {
        const auto n = ::read(fd, bytes, sizeof(bytes));
        if (n < 0 && errno == EINTR)
            continue;
        if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK))
            return;
        if (n <= 0 || pending.size() + n > (kind == Kind::Link ? 8192 : 8 * 1024 * 1024)) {
            if (n != 0)
                pending.clear();
            break;
        }
        pending.append(bytes, n);
    }
    notifier->setEnabled(false);
    deleteLater();
    auto data = std::move(pending);
    if (kind == Kind::Link) {
        if (data.endsWith('+')) {
            data.chop(1);
            const auto result = QJsonDocument::fromJson(data).array();
            if (result.size() == 1 && !result.first().toString().isEmpty()) {
                emit finished(result, "OSC 8 · Exact encoded address", true);
                return;
            }
        }
        emit finished({}, data == "changed" ? "Output changed · Return to live output to inspect again" :
                          data == "missing" ? "No OSC 8 link at this cell" :
                          data == "unsupported" ? "Destination is too long or not a printable ASCII URI" :
                          "Link unavailable", false);
        return;
    }
    if (kind == Kind::Marked && !data.endsWith('+')) {
        emit finished({}, data == "changed" ? "Output changed before the marked range loaded" :
                          data == "limit" ? "Marked range exceeds the capture limit" :
                          data == "missing" ? "No complete retained OSC 133 range" :
                          "Marked text unavailable", false);
        return;
    }
    if (data == "changed") {
        emit finished({}, "Screen only · Output changed before history loaded", false);
        return;
    }
    const bool gap = data.endsWith('~');
    QJsonDocument doc;
    if (gap || data.endsWith('+')) {
        data.chop(1);
        doc = QJsonDocument::fromJson(data);
    }
    if (!doc.isArray()) {
        emit finished({}, "Screen only · History unavailable", false);
        return;
    }
    const auto rows = doc.array();
    if (kind == Kind::Marked)
        emit finished(rows, "OSC 133 · Displayed cells only · Not shell history", true);
    else
        emit finished(rows, QString("Screen + %1 history rows").arg(rows.size()) +
                            (gap ? " · Earlier output lost" : ""), true);
}

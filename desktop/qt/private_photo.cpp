#include "private_photo.h"
#include "announce.h"
#include "kept_files.h"

#include <QCheckBox>
#include <QFutureWatcher>
#include <QPainter>
#include <QScrollArea>
#include <QVBoxLayout>
#include <QtConcurrentRun>
#include <cstring>

namespace {
struct Photo {
    QImage image;
    QString description;
};

Photo pixels(int code, const QByteArray &raw, const QString &project, const QJsonObject &selection, int size)
{
    const auto data = QJsonDocument::fromJson(raw).object();
    const auto refusal = data["refused"];
    if (refusal == "stale") return {{}, "File or root changed. Refresh Files and choose the intended version."};
    if (refusal == "exhausted") return {{}, "Photo exceeds a preview limit. No partial image shown."};
    if (refusal == "unsupported") return {{}, "Cannot decode a complete supported JPEG. Check the format and orientation data."};
    const Photo unavailable{{}, "No verified photo received. Check permissions, refresh Files or choose a smaller JPEG."};
    if (code || data["project"] != project || data["selection"] != selection || data["size"] != QString::number(size))
        return unavailable;
    const int w = data["source_width"].toInt(), h = data["source_height"].toInt();
    const int orientation = data["orientation"].toInt();
    if (w < 1 || w > 8192 || h < 1 || h > 8192 || w * h > 16'000'000 || orientation < 1 || orientation > 8)
        return unavailable;
    int factor = 1;
    while (qMax(w, h) > 1600 * factor) factor *= 2;
    const int width = ((orientation >= 5 ? h : w) + factor - 1) / factor;
    const int height = ((orientation >= 5 ? w : h) + factor - 1) / factor;
    if (data["width"].toInt() != width || data["height"].toInt() != height) return unavailable;
    const auto rgb = QByteArray::fromBase64(data["rgb"].toString().toLatin1(), QByteArray::AbortOnBase64DecodingErrors);
    if (rgb.size() != width * height * 3) return unavailable;

    // No format plugins, paths or EXIF in the desktop. Packed source rows
    // need not have the alignment of an owning QImage scan line.
    QImage image(width, height, QImage::Format_RGB888);
    if (image.isNull()) return unavailable;
    for (int y = 0; y < height; ++y)
        std::memcpy(image.scanLine(y), rgb.constData() + y * width * 3, width * 3);
    const auto description = QString("JPEG · Source %1 × %2 · Orientation %3 · %4 %5 × %6")
        .arg(w).arg(h).arg(orientation).arg(factor == 1 ? "Oriented preview" : "Reduced preview").arg(width).arg(height);
    return {std::move(image), description};
}

class Picture final : public QWidget {
public:
    explicit Picture(const Photo &photo) : image(photo.image)
    {
        setObjectName("photoPixels");
        setAccessibleName(photo.description);
        setAccessibleDescription("Private JPEG preview. No caption or location metadata read into the desk.");
    }
    void setActual(bool checked)
    {
        actual = checked;
        setMinimumSize(actual ? image.size() : QSize(0, 0));
        update();
    }

private:
    void paintEvent(QPaintEvent *) override
    {
        const auto target = actual ? image.size() : image.size().scaled(size(), Qt::KeepAspectRatio);
        QRect area(QPoint(), target);
        area.moveCenter(rect().center());
        QPainter painter(this);
        painter.setRenderHint(QPainter::SmoothPixmapTransform, !actual);
        painter.drawImage(area, image);
    }
    QImage image;
    bool actual = false;
};
} // namespace

void openPrivatePhoto(QDialog *parent, const PrivateFileView &file, int size)
{
    auto *dialog = new QDialog(parent);
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setObjectName("privatePhoto");
    dialog->setWindowTitle("JPEG · Private snapshot");
    dialog->resize(760, 620);
    auto *layout = new QVBoxLayout(dialog);
    auto *origin = new QLabel(file.origin);
    auto *status = new QLabel("Checking the selected version and decoding the photo…");
    status->setObjectName("photoStatus");
    auto *version = new QLabel("Private photo");
    version->setObjectName("photoVersion");
    for (auto *label : {origin, status, version}) {
        label->setTextFormat(Qt::PlainText);
        label->setWordWrap(true);
        layout->addWidget(label);
    }
    version->hide();
    auto *canvas = new QScrollArea;
    canvas->setAccessibleName("Oriented JPEG preview");
    canvas->setWidgetResizable(true);
    layout->addWidget(canvas, 1);
    auto *note = new QLabel("One JPEG only · Up to 8 MiB, 8192 pixels per side and 16 megapixels. Preview up to 1600 pixels per side. No location or caption shown.");
    note->setWordWrap(true);
    layout->addWidget(note);
    auto *bar = new QHBoxLayout;
    auto *actual = new QCheckBox("Actual preview size");
    actual->setObjectName("photoActual");
    actual->setEnabled(false);
    bar->addWidget(actual);
    bar->addStretch();
    auto *keep = new QPushButton;
    keep->setObjectName("keepPhoto");
    keep->setAutoDefault(false);
    keep->hide();
    bar->addWidget(keep);
    auto *close = new QPushButton("Close");
    close->setAutoDefault(false);
    bar->addWidget(close);
    layout->addLayout(bar);
    QObject::connect(close, &QPushButton::clicked, dialog, &QDialog::reject);
    dialog->open();
    fetchOutput(dialog, QStringList{"files-read", file.project, "--photo"} + file.guard,
        [=](int code, QByteArray raw) {
            auto *watch = new QFutureWatcher<Photo>(dialog);
            QObject::connect(watch, &QFutureWatcher<Photo>::finished, dialog, [=] {
                watch->deleteLater();
                const auto result = watch->result();
                status->setText(result.description);
                announce(status, result.description);
                if (result.image.isNull()) return;
                auto *picture = new Picture(result);
                canvas->setWidget(picture);
                actual->setEnabled(true);
                QObject::connect(actual, &QCheckBox::toggled, picture, &Picture::setActual);
                if (file.kept) file.kept->offerProjection(dialog, keep, version, file, "JPEG");
            });
            watch->setFuture(QtConcurrent::run(pixels, code, std::move(raw), file.project, file.selection, size));
        }, QJsonDocument(file.selection).toJson(QJsonDocument::Compact), 10 << 20);
}

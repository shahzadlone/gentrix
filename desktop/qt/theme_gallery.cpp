#include "theme_gallery.h"
#include "colors.h"

#include <QApplication>
#include <QComboBox>
#include <QFocusEvent>
#include <QInputMethodEvent>
#include <QKeyEvent>
#include <QMouseEvent>
#include <QLabel>
#include <QListWidget>
#include <QPainter>
#include <QScroller>
#include <QSignalBlocker>
#include <QVBoxLayout>

namespace {
enum Scope { All, Dark, Light, Vim };
enum Role { ThemeName = Qt::UserRole, Tone, VimInspired };
constexpr int stripe = 24, swatchHeight = 32;

void setSwatches(QListWidgetItem *item, const QJsonObject &colors)
{
    QPixmap swatches(4 * stripe, swatchHeight);
    swatches.fill(Qt::transparent);
    QPainter painter(&swatches);
    int x = 0;
    for (const auto *channel : {"base", "panel", "accent", "secondary"}) {
        painter.fillRect(x, 0, stripe - 1, swatchHeight, QColor(colors.value(channel).toString()));
        x += stripe;
    }
    painter.end();
    // Keep the actual swatches even when the native style tints selected icons.
    QIcon icon(swatches);
    icon.addPixmap(swatches, QIcon::Selected);
    item->setIcon(icon);
    item->setData(Qt::AccessibleDescriptionRole, QString("Base %1, panel %2, accent %3, secondary %4")
        .arg(colors.value("base").toString(), colors.value("panel").toString(),
             colors.value("accent").toString(), colors.value("secondary").toString()));
}
} // namespace

ThemeGallery::ThemeGallery(QWidget *parent)
    : QWidget(parent), filter(new QComboBox), selected(new QLabel), tiles(new QListWidget)
{
    auto *body = new QVBoxLayout(this);
    body->setContentsMargins(0, 0, 0, 0);
    auto *header = new QHBoxLayout;
    filter->setObjectName("galleryFilter");
    filter->setAccessibleName("Filter themes");
    filter->addItems({"All", "Dark", "Light", "Vim"});
    header->addWidget(filter);
    header->addStretch();
    header->addWidget(selected);
    body->addLayout(header);
    auto *hint = new QLabel("Hover or use arrows to preview. Click or press Enter to choose.");
    hint->setWordWrap(true);
    body->addWidget(hint);
    body->addWidget(tiles, 1);

    tiles->setObjectName("themeTiles");
    tiles->setAccessibleName("Theme swatches");
    tiles->setAccessibleDescription(hint->text() + " Escape dismisses the preview.");
    tiles->setViewMode(QListView::IconMode);
    tiles->setMovement(QListView::Static);
    tiles->setResizeMode(QListView::Adjust);
    tiles->setIconSize(QSize(4 * stripe, swatchHeight));
    tiles->setSpacing(5);
    tiles->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
    tiles->setEditTriggers(QAbstractItemView::NoEditTriggers);
    // The native selection marks the draft. Moving the current index only previews.
    tiles->setSelectionMode(QAbstractItemView::NoSelection);
    tiles->setMouseTracking(true);
    QScroller::grabGesture(tiles->viewport(), QScroller::TouchGesture);
    for (const auto &name : deskThemes()) {
        const auto colors = deskSwatches(name);
        const auto vim = deskVimLabel(name);
        auto *item = new QListWidgetItem(vim.isEmpty() ? name : vim, tiles);
        item->setData(ThemeName, name);
        item->setData(Tone, deskLightPanel(QColor(colors.value("panel").toString())) ? Light : Dark);
        item->setData(VimInspired, !vim.isEmpty());
        setSwatches(item, colors);
    }
    customTile = new QListWidgetItem("Custom", tiles);
    customTile->setData(ThemeName, "Custom");
    setChoice("Source", deskSwatches("Source"));

    connect(filter, &QComboBox::currentIndexChanged, this, &ThemeGallery::refilter);
    connect(tiles, &QListWidget::itemClicked, this, &ThemeGallery::choose);
    connect(tiles, &QListWidget::currentItemChanged, this, [this](QListWidgetItem *item) {
        if (tiles->hasFocus() && !QApplication::mouseButtons())
            previewTile(item);
    });
    filter->installEventFilter(this);
    tiles->installEventFilter(this);
    tiles->viewport()->installEventFilter(this);
}

void ThemeGallery::setChoice(const QString &theme, const QJsonObject &custom)
{
    const QSignalBlocker blocked(tiles);
    if (customColors != custom) {
        customColors = custom;
        setSwatches(customTile, custom.isEmpty() ? deskSwatches("Source") : custom);
    }
    if (choice && choice->data(ThemeName).toString() == theme)
        return;
    for (int i = 0; i < tiles->count(); ++i) {
        auto *item = tiles->item(i);
        if (item->data(ThemeName).toString() == theme) {
            select(item);
            return;
        }
    }
}

void ThemeGallery::refilter()
{
    dismissPreview();
    const QSignalBlocker blocked(tiles);
    const int scope = filter->currentIndex();
    // Like the separate Custom slot in Studio, Custom remains available in every filter.
    for (int i = 0; i < tiles->count(); ++i) {
        auto *item = tiles->item(i);
        const bool match = scope == All || item == customTile ||
            (scope == Vim ? item->data(VimInspired).toBool() : item->data(Tone).toInt() == scope);
        item->setHidden(!match);
    }
    select(choice);
}

void ThemeGallery::select(QListWidgetItem *item)
{
    const QSignalBlocker blocked(tiles);
    choice = item;
    selected->setText("Selected: " + item->text());
    tiles->selectionModel()->select(tiles->indexFromItem(item), QItemSelectionModel::ClearAndSelect);
    for (int i = 0; item->isHidden(); ++i)
        item = tiles->item(i);
    tiles->setCurrentItem(item, QItemSelectionModel::NoUpdate);
    tiles->scrollToItem(item);
}

void ThemeGallery::choose(QListWidgetItem *item)
{
    if (!item || item->isHidden())
        return;
    dismissPreview();
    select(item);
    emit chosen(item->data(ThemeName).toString());
}

void ThemeGallery::previewTile(QListWidgetItem *item)
{
    if (!item || item->isHidden() || item == choice) {
        dismissPreview();
        return;
    }
    const auto name = item->data(ThemeName).toString();
    if (previewed != name) {
        previewed = name;
        emit preview(name);
    }
}

bool ThemeGallery::dismissPreview()
{
    if (previewed.isEmpty())
        return false;
    previewed.clear();
    emit preview({});
    return true;
}

bool ThemeGallery::eventFilter(QObject *object, QEvent *event)
{
    switch (event->type()) {
    case QEvent::FocusIn:
        if (object == tiles && static_cast<QFocusEvent *>(event)->reason() != Qt::MouseFocusReason)
            previewTile(tiles->currentItem());
        break;
    case QEvent::InputMethod:
        preedit = !static_cast<QInputMethodEvent *>(event)->preeditString().isEmpty();
        break;
    case QEvent::MouseMove:
        if (object == tiles->viewport()) {
            const auto *mouse = static_cast<QMouseEvent *>(event);
            if (!mouse->buttons())
                previewTile(tiles->itemAt(mouse->position().toPoint()));
        }
        break;
    case QEvent::Leave:
        if (object == tiles || object == tiles->viewport())
            dismissPreview();
        break;
    case QEvent::FocusOut:
        preedit = false;
        [[fallthrough]];
    case QEvent::WindowDeactivate:
    case QEvent::Hide:
        dismissPreview();
        break;
    case QEvent::ShortcutOverride:
    case QEvent::KeyPress: {
        const auto *key = static_cast<QKeyEvent *>(event);
        const bool escape = key->key() == Qt::Key_Escape;
        const bool activate = key->key() == Qt::Key_Return || key->key() == Qt::Key_Enter || key->key() == Qt::Key_Space;
        if (!activate && !(escape && (preedit || !previewed.isEmpty())))
            break;
        // Don't let activation (including IME confirmation) reach a dialog default button.
        event->accept();
        if (event->type() == QEvent::ShortcutOverride)
            return true;
        if (escape)
            dismissPreview();
        else if (!preedit && !key->isAutoRepeat() && !(key->modifiers() & ~Qt::KeypadModifier)) {
            if (object == filter)
                filter->showPopup();
            else
                choose(tiles->currentItem());
        }
        return true;
    }
    default:
        break;
    }
    return false;
}

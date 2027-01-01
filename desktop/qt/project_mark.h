#pragma once

#include <QComboBox>
#include <QJsonObject>
#include <QPainter>
#include <QPainterPath>
#include <QTreeWidget>
#include <QHBoxLayout>

namespace ProjectMark {

struct Swatch { const char *name; QRgb rgb; };
inline constexpr Swatch colors[] = {
    {"Blue", 0x4598ff}, {"Teal", 0x18c3ad}, {"Green", 0x84bf39}, {"Amber", 0xf9b43e},
    {"Coral", 0xff7262}, {"Rose", 0xf071b7}, {"Violet", 0xa184ff}, {"Slate", 0x8594a9},
};
inline constexpr const char *shapes[] = {"Circle", "Square", "Diamond", "Triangle", "Hexagon"};

// Light and dark edges keep the shape visible on both the surface and
// selection colors. Do not let the native style tint a selected mark.
inline QIcon icon(const QString &shape, QRgb fill)
{
    QPainterPath path;
    if (shape == "circle") path.addEllipse(QRectF(2, 2, 12, 12));
    else if (shape == "square") path.addRoundedRect(QRectF(2, 2, 12, 12), 1, 1);
    else if (shape == "diamond") path.addPolygon({{8, 1.5}, {14.5, 8}, {8, 14.5}, {1.5, 8}});
    else if (shape == "triangle") path.addPolygon({{8, 1.5}, {14.5, 14}, {1.5, 14}});
    else if (shape == "hexagon") path.addPolygon({{5, 2}, {11, 2}, {14.5, 8}, {11, 14}, {5, 14}, {1.5, 8}});
    else return {};
    path.closeSubpath();
    QPixmap image(32, 32);
    image.setDevicePixelRatio(2);
    image.fill(Qt::transparent);
    QPainter p(&image);
    p.setRenderHint(QPainter::Antialiasing);
    p.setBrush(QColor::fromRgb(fill));
    p.setPen(QPen(Qt::white, 2.5, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    p.drawPath(path);
    p.setPen(QPen(Qt::black, 1, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
    p.drawPath(path);
    p.end();
    QIcon result(image);
    result.addPixmap(image, QIcon::Selected);
    return result;
}

inline void apply(QTreeWidgetItem *row, const QJsonObject &mark)
{
    if (mark.isEmpty()) return;
    const auto shape = mark["icon"].toString();
    for (const auto &color : colors) {
        if (mark["color"].toString().compare(color.name, Qt::CaseInsensitive)) continue;
        const auto label = QString::fromLatin1(color.name) + " " + shape;
        row->setIcon(0, icon(shape, color.rgb));
        row->setData(0, Qt::AccessibleDescriptionRole, label);
        row->setToolTip(0, label);
        return;
    }
}

inline void copy(const QTreeWidgetItem *source, QTreeWidgetItem *row, int column = 0)
{
    if (source->icon(0).isNull()) return;
    row->setIcon(column, source->icon(0));
    const auto label = source->data(0, Qt::AccessibleDescriptionRole).toString();
    const auto description = row->data(column, Qt::AccessibleDescriptionRole).toString();
    row->setData(column, Qt::AccessibleDescriptionRole, description.isEmpty() ? label : label + " · " + description);
    row->setToolTip(column, label);
}

class Picker final : public QWidget {
public:
    Picker()
    {
        auto *box = new QHBoxLayout(this);
        box->setContentsMargins(0, 0, 0, 0);
        shape->setObjectName("projectIcon");
        shape->setAccessibleName("Project icon");
        shape->addItem("None");
        for (const auto *name : shapes) shape->addItem(name, QString::fromLatin1(name).toLower());
        color->setObjectName("projectColor");
        color->setAccessibleName("Project icon color");
        for (const auto &swatch : colors) color->addItem(swatch.name, QString::fromLatin1(swatch.name).toLower());
        box->addWidget(shape);
        box->addWidget(color);
        setFocusProxy(shape);
        connect(shape, &QComboBox::currentIndexChanged, this, [this] { updateColors(); });
        connect(color, &QComboBox::currentIndexChanged, this, [this] { updateShapes(); });
        updateColors();
        updateShapes();
    }

    void load(const QJsonObject &mark)
    {
        color->setCurrentIndex(qMax(0, color->findData(mark["color"].toString())));
        shape->setCurrentIndex(qMax(0, shape->findData(mark["icon"].toString())));
    }

    QJsonObject value() const
    {
        if (!shape->currentIndex()) return {};
        return {{"icon", shape->currentData().toString()}, {"color", color->currentData().toString()}};
    }

    QComboBox *shape = new QComboBox, *color = new QComboBox;

private:
    void updateColors()
    {
        color->setEnabled(shape->currentIndex() > 0);
        const auto name = shape->currentData().toString();
        for (int i = 0; i < color->count(); ++i) color->setItemIcon(i, icon(name, colors[i].rgb));
    }

    void updateShapes()
    {
        const auto rgb = colors[color->currentIndex()].rgb;
        for (int i = 1; i < shape->count(); ++i) shape->setItemIcon(i, icon(shape->itemData(i).toString(), rgb));
    }
};

} // namespace ProjectMark

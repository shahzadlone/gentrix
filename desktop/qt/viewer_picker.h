#pragma once

#include "desk.h"
#include "visible_choice.h"
#include "search.h"

#include <QComboBox>
#include <QHBoxLayout>
#include <QLabel>

// Each offer points to one existing, immutable reader. A close invalidates
// that choice, never promoting another window into the same index.
class ViewerPicker final : public QWidget {
public:
    ViewerPicker(QDialog *layer, VisibleChoice &choice, QLabel *guide) : QWidget(layer)
    {
        auto *bar = new QHBoxLayout(this);
        bar->setContentsMargins(0, 0, 0, 0);
        auto *label = new QLabel("Already open here");
        label->setBuddy(choices);
        bar->addWidget(label);
        choices->setObjectName("openViewers");
        choices->setAccessibleName("Read-only windows for this task in this app at preview");
        choices->setToolTip("Displayed frame at preview, not live status. Refresh to check again.");
        choices->setPlaceholderText("Choose a viewer");
        bar->addWidget(choices, 1);
        reveal->setObjectName("showViewer");
        reveal->setAutoDefault(false);
        reveal->setToolTip("Raise this read-only window without jumping or attaching again");
        bar->addWidget(reveal);
        connect(choices, &QComboBox::currentIndexChanged, this, [this, &choice] {
            choice.cancel();
            reveal->setEnabled(selected());
        });
        choice.bind(reveal, guide, [this, layer] {
            QPointer<QWidget> viewer = selected();
            if (!viewer || !acceptLayer(layer) || !viewer || !viewer->isVisible()) return;
            if (viewer->isMinimized()) viewer->setWindowState(viewer->windowState() & ~Qt::WindowMinimized);
            if (!viewer || QApplication::activeModalWidget()) return;
            viewer->raise();
            if (viewer && !QApplication::activeModalWidget()) viewer->activateWindow();
        });
        hide();
    }

    QPushButton *showButton() const { return reveal; }
    quint64 number() const { return choices->currentData().toULongLong(); }

    void offer(const Ticket &ticket)
    {
        if (views.isEmpty() && ticket.task.isEmpty()) return;
        offerSnapshot(ticket.task.isEmpty() ? QList<OpenViewer>{} : openViewers(ticket));
    }

    void offerSnapshot(QList<OpenViewer> readers, quint64 preferred = 0)
    {
        delete std::exchange(watch, nullptr);
        choices->hidePopup();
        choices->clear();
        views = std::move(readers);
        setVisible(!views.isEmpty());
        if (views.isEmpty()) return;
        watch = new QObject(this);
        for (int i = 0; i < views.size(); ++i) {
            const auto &view = views.at(i);
            const auto name = QString("Viewer %1").arg(view.number);
            choices->addItem(name + " · " + (view.window ? view.display : QString("Closed")), view.number);
            if (!view.window) continue;
            connect(view.window, &QObject::destroyed, watch, [this, i, name] {
                choices->setItemText(i, name + " · Closed");
                if (choices->currentIndex() == i) reveal->setEnabled(false);
            });
        }
        choices->setCurrentIndex(preferred ? choices->findData(preferred) : views.size() == 1 ? 0 : -1);
        reveal->setEnabled(selected());
    }

private:
    QWidget *selected() const
    {
        const auto index = choices->currentIndex();
        if (index < 0) return nullptr;
        const auto &window = views.at(index).window;
        return window && window->isVisible() ? window.data() : nullptr;
    }

    QObject *watch = nullptr;
    QList<OpenViewer> views;
    QComboBox *choices = new QComboBox;
    QPushButton *reveal = new QPushButton("Show window");
};

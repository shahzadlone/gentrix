#pragma once

#include <QWidget>

// A platform commit can arrive at the new focus object after reset. Once an
// unfinished composition is cancelled, require a fresh start in this window.
struct InputFence {
    bool cancelledPreedit = false;
};

QWidget *makePane(QWidget *parent, const QString &id, bool readOnly, InputFence &fence);

#pragma once

#include <QString>
#include <optional>

class QWidget;
struct PrivateFileView;

// A small snapshot never needs its original file again. Larger tables must
// come from a separate, explicitly chosen read of the original Files key.
void openPrivateTable(QWidget *parent, const PrivateFileView &file, char delimiter, const std::optional<QString> &text, int size);

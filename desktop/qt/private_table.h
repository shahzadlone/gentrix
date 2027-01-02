#pragma once

#include <QString>
#include <optional>

class QDialog;
struct PrivateFileView;

// A small snapshot never needs its original file again. Larger tables must
// come from a separate, explicitly chosen read of the original Files key.
void openPrivateTable(QDialog *parent, const PrivateFileView &file, char delimiter, const std::optional<QString> &text, int size);

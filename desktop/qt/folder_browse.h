#pragma once

#include <QFileDialog>
#include <QLineEdit>

inline void browseStartingFolder(QWidget *parent, QLineEdit *path)
{
    auto *dialog = new QFileDialog(parent, "Choose an existing folder", QDir::homePath());
    dialog->setAttribute(Qt::WA_DeleteOnClose);
    dialog->setFileMode(QFileDialog::Directory);
    dialog->setOption(QFileDialog::ReadOnly);
    dialog->setOption(QFileDialog::DontResolveSymlinks);
    dialog->setSupportedSchemes({"file"});
    QObject::connect(dialog, &QFileDialog::fileSelected, path, &QLineEdit::setText);
    dialog->open();
}

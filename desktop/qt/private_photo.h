#pragma once

class QDialog;
struct PrivateFileView;

void openPrivatePhoto(QDialog *parent, const PrivateFileView &file, int size);

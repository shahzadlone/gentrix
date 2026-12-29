#pragma once
#include <functional>

class QWidget;

void openProfile(QWidget *parent, std::function<void(bool detailedMaps)> applied);

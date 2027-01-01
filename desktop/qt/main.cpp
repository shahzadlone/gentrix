#include "desk.h"
#include "profile.h"

#include <QApplication>
#include <QCommandLineParser>
#include <QDir>
#include <QSet>

int main(int argc, char **argv)
{
    QCoreApplication::setAttribute(Qt::AA_UseStyleSheetPropagationInWidgetStyles);
    QApplication app(argc, argv);
    app.setApplicationName("gentrix-qt");
    app.setApplicationDisplayName("Gentrix");
    QCommandLineParser parser;
    parser.setApplicationDescription("Open the local desk, or attach to named panes. Closing never ends jobs.");
    parser.addHelpOption();
    parser.addOption({"settings", "Edit the local profile without starting the desk, services or a shell."});
    parser.addOption({"safe-mode", "Back up or repair settings offline, or open a desk with built-in shortcuts and no initial launch."});
    parser.addOption({"read-only", "View output without requesting input control."});
    parser.addOption({"cwd", "Start a clean desk in this folder or review existing local work.", "path"});
    parser.addPositionalArgument("PANE", "Full pane IDs from gentrix list.", "[PANE...]");
    parser.process(app);
    const auto panes = parser.positionalArguments();
    if (parser.isSet("settings") || parser.isSet("safe-mode")) {
        if (parser.isSet("cwd") || parser.isSet("read-only") || !panes.isEmpty() ||
            parser.optionNames().count("settings") + parser.optionNames().count("safe-mode") != 1) {
            qCritical("Use --settings or --safe-mode alone, without --cwd, --read-only or pane IDs.");
            return 2;
        }
        showDesk(parser.isSet("safe-mode") ? makeSafeMode() : makeSettings());
        return app.exec();
    }
    QString directory;
    if (parser.isSet("cwd")) {
        const auto path = parser.value("cwd");
        if (path.isEmpty() || parser.values("cwd").size() != 1 || parser.isSet("read-only") || !panes.isEmpty()) {
            qCritical("Use --cwd PATH once on a writable desk, without pane IDs.");
            return 2;
        }
        // Preserve symlink/.. traversal until the host opens the directory.
        directory = QDir::isAbsolutePath(path) ? path : QDir::currentPath() + '/' + path;
    }
    QSet<QString> unique;
    for (const auto &id : panes) {
        if (unique.contains(id)) {
            qCritical("The same pane was requested twice.");
            return 2;
        }
        unique.insert(id);
    }
    showDesk(makeDesk(panes, parser.isSet("read-only"), directory));
    return app.exec();
}

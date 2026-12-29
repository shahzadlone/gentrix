#include "desk.h"

#include <QApplication>
#include <QCommandLineParser>
#include <QSet>

int main(int argc, char **argv)
{
    QApplication app(argc, argv);
    app.setApplicationName("gentrix-qt");
    app.setApplicationDisplayName("Gentrix");
    QCommandLineParser parser;
    parser.setApplicationDescription("Attach to running Gentrix panes. Closing detaches without ending jobs.");
    parser.addHelpOption();
    parser.addOption({"read-only", "View output without requesting input control."});
    parser.addPositionalArgument("PANE", "Full pane IDs from gentrix list.", "PANE...");
    parser.process(app);
    const auto panes = parser.positionalArguments();
    if (panes.isEmpty())
        parser.showHelp(2);
    QSet<QString> unique;
    for (const auto &id : panes) {
        if (unique.contains(id)) {
            qCritical("The same pane was requested twice.");
            return 2;
        }
        unique.insert(id);
    }
    auto desk = makeDesk(panes, parser.isSet("read-only"));
    desk->show();
    return app.exec();
}

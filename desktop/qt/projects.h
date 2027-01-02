#pragma once

#include "file_opener.h"
#include "search.h"
#include "review_log.h"
#include "tab_delivery.h"
#include <QCache>
#include <QSet>
#include <QString>
#include <QWidget>
#include <QJsonObject>
#include <functional>

class QPushButton;
class QCheckBox;
class QLabel;
class RailWidth;
class QComboBox;
class QScrollArea;
class QHBoxLayout;
class ChangeSearch;
class ProjectFiles;
class KeptFiles;
class FileDrafts;

struct FilePosition {
    struct Folder {
        QString version, anchor;
        int pages;
    };
    QList<Folder> folders;
    FileOpeners openers;
    QString selected, top;
    int horizontal = 0;
    bool hidden = false, limited = false;
};

using ReviewFolds = QCache<QJsonValue, QSet<QString>>;

struct ChangePosition {
    QString filter, pin, index, top;
    QJsonObject selection, side, comparison;
    int horizontal = 0;
    bool hideTests = false, hideGenerated = false, tree = false;
    QSet<QByteArray> collapsed;
    ReviewFolds folds{16};
};

class ProjectInspector final : public QWidget {
public:
    ProjectInspector(QHBoxLayout *body, QWidget *parent, std::function<void()> close, std::function<void()> showFiles, bool writable);
    void place(bool sheet, const QRect &slot);
    void fitSheet(const QRect &slot);
    QSize sizeHint() const override { return {maximumWidth(), QWidget::sizeHint().height()}; }
    QSize minimumSizeHint() const override;
    void follow(const QJsonObject &instance, const QString &project, const QString &space, bool browse);
    void clear();
    QString pinnedProject() const { return pinned.project; }

private:
    struct Target {
        QJsonObject owner;
        QString project, space;
        bool operator==(const Target &) const = default;
    } active, pinned;
    void bind(bool browse);
    void rememberView();
    void leavePanel();
    void refresh();
    void describe();
    bool verified(const QString &root);
    QJsonObject owner;
    QString id, verifiedRoot, pinnedRoot;
    QPushButton *reveal;
    QJsonObject destination;
    QCache<QString, ChangePosition> positions{64};
    QCache<QString, FilePosition> trees{32};
    ProjectFiles *browser = nullptr;
    KeptFiles *kept;
    ChangeSearch *review = nullptr;
    QCheckBox *pinRoot;
    QLabel *context;
    FileDrafts *const drafts;
    bool files = false;
    static constexpr int filesDefault = 340, changesDefault = 390;
    struct PanelState {
        int filesWidth = filesDefault, changesWidth = changesDefault, section = 0;
    };
    QCache<QString, PanelState> panels{32};
    PanelState *panelState = nullptr;
    QHBoxLayout *const body;
    RailWidth *divider;
    QCheckBox *hiddenNames;
    QComboBox *section;
    QScrollArea *scroll;
};

struct ProjectReading {
    Ticket selected;
    QString query, scope, project, root, branch;
    SearchFilter::QueryRange range;
    TreePlace catalog, panes;
    QSet<QString> questions, groups;
    QString visibility;
    QJsonObject foreground;
};

struct ProjectVisit {
    Ticket origin;
    QJsonObject adoption;
    WindowNames names;
    PreviewMap map;
    std::optional<ProjectReading> returning;
    std::function<void(ProjectReading)> jump;
    LinkedPreview linked;
};

enum class ProjectAccess { Observe, Catalog, Host };

void openProjects(QWidget *parent, const QString &space, const QString &spaceName, const QJsonObject &layout,
                  ProjectVisit visit, ProjectAccess access, ReviewLog record, StartTab openShell);

#pragma once

#include <QFile>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QProcess>
#include <QTimer>
#include <QVBoxLayout>
#include <QWebEnginePage>
#include <QWebEngineProfile>
#include <QWebEngineScript>
#include <QWebEngineSettings>
#include <QWebEngineUrlRequestInterceptor>
#include <QWebEngineView>

// A single inspection receipt lives exactly as long as this view. The guest
// has no host object, file URL, inspector connection or command channel.
class ReviewView final : public QWidget {
    static constexpr auto document = R"HTML(<!doctype html>
<html lang="en"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Gents pack review</title>
<style>
:root{color-scheme:dark;background:#101513;color:#e9f2ee;font:14px/1.4 system-ui,sans-serif;
  --mint:#5ceca1;--line:#36443e;--muted:#aec1b8;--warm:#ffbf87}
*{box-sizing:border-box}body{margin:0 auto;padding:14px;max-width:620px;overflow-wrap:anywhere}
header,section,nav,footer{display:flex;align-items:center;justify-content:space-between;gap:8px}
header{height:20px;margin-bottom:12px;color:var(--mint);font-size:12px;font-weight:600}
header strong{letter-spacing:1.5px;color:var(--muted)}
article{background:#1a2822;border:1px solid #354d40;border-radius:9px;padding:12px;min-height:120px}
#source{font:12px/16px monospace;color:var(--mint)}h1{margin:4px 0 8px;font:600 22px/27px system-ui}
dl{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin:0}
dt,footer,p{color:var(--muted);font-size:12px}dd{margin:2px 0 0;font-weight:500;font-size:13px}
section{margin:12px 0 6px;line-height:18px}code{font:13px monospace;color:var(--muted)}
a{flex:1;text-align:center;padding:0 3px;border-radius:7px;line-height:42px;white-space:nowrap;
  font-size:14px;font-weight:600;text-decoration:none;background:var(--mint);color:#081a10;border:1px solid transparent}
a+a{color:#e9f2ee;background:#222c28;border-color:var(--line)}
a:hover{background:#80f7b6}a+a:hover{background:#314239}a:focus-visible{outline:2px solid white;outline-offset:2px}
nav[aria-busy=true]{opacity:.65;pointer-events:none}p{margin:9px 0 14px}
output{display:block;background:#161d1b;border-left:3px solid currentColor;padding:10px 12px;color:var(--mint)}
output[data-warn=true]{color:var(--warm)}#detail{display:block;margin-top:5px;font:13px/1.5 monospace;color:#c7d9d0;white-space:pre-line}
footer{margin-top:16px;border-top:1px solid var(--line);padding-top:11px;flex-wrap:wrap}
@media(max-width:295px){nav{align-items:stretch;flex-direction:column}dl{grid-template-columns:1fr}section{flex-wrap:wrap}}
</style>
<header><strong>PACK REVIEW</strong>Offline</header>
<article><div id="source"></div><h1></h1><dl></dl></article>
<section><strong>Gents CLI</strong><code>config validate</code></section>
<nav aria-label="Validate a pack"><a href="https://review.invalid/current">Current pack</a><a href="https://review.invalid/retired">Retired field</a></nav>
<p>Retired field adds <code>enable_bash</code>.</p>
<output aria-live="polite"><strong>Choose a pack to validate</strong><span id="detail">One approved row · Shape check only</span></output>
<footer><span>pack_config.json</span><span>No apply · No model call</span></footer>
</html>)HTML";

    struct Network final : QWebEngineUrlRequestInterceptor {
        void interceptRequest(QWebEngineUrlRequestInfo &info) override {
            if (info.requestUrl().scheme() != "data" || info.resourceType() != QWebEngineUrlRequestInfo::ResourceTypeMainFrame)
                info.block(true);
        }
    } network;

    // Only the bundled, inert document can load. The two links are intents,
    // not destinations: even a recognized navigation is always cancelled.
    struct Page final : QWebEnginePage {
        ReviewView &owner;
        bool initial = true;
        Page(QWebEngineProfile &profile, ReviewView &view) : QWebEnginePage(&profile), owner(view) {}
        bool acceptNavigationRequest(const QUrl &url, NavigationType type, bool main) override {
            if (main && initial && url.scheme() == "data") {
                initial = false;
                return true;
            }
            if (main && type == NavigationTypeLinkClicked && owner.active) {
                if (url == QUrl("https://review.invalid/current")) owner.check(false);
                if (url == QUrl("https://review.invalid/retired")) owner.check(true);
            }
            return false;
        }
    };

    // Member order matters: the off-the-record profile must outlive its page.
    QWebEngineProfile profile;
    Page page{profile, *this};
    QWebEngineView web{&page, this};
    QProcess cli;
    QTimer deadline;
    const QString executable;
    QJsonArray row;
    bool active = false, retired = false;

    static bool sandboxed(qint64 pid) {
        // Check the actual Linux renderer before disclosing the approved row.
        QFile status(QString("/proc/%1/status").arg(pid));
        if (pid <= 0 || !status.open(QIODevice::ReadOnly)) return false;
        auto fields = status.readAll().split('\n');
        for (const auto &field : fields) {
            if (field.startsWith("NSpid:"))
                return field.simplified().count(' ') >= 2 && fields.contains("NoNewPrivs:\t1") && fields.contains("Seccomp:\t2");
        }
        return false;
    }

    void stop(const char *state, QString reason) {
        active = false;
        row = {};
        deadline.stop();
        if (cli.state() != QProcess::NotRunning) cli.kill();
        web.hide();
        auto *notice = new QLabel(reason, this);
        notice->setWordWrap(true);
        notice->setAlignment(Qt::AlignCenter);
        layout()->addWidget(notice);
        setProperty("state", state);
    }

    void loaded(bool ok, const QJsonObject &read) {
        if (property("state") != "loading") return;
        const qint64 pid = page.renderProcessPid();
        if (!ok || !sandboxed(pid)) {
            stop("failed", "Cannot open a sandboxed review. No row was sent.");
            return;
        }
        setProperty("renderer", pid);
        row = read["row"].toArray();
        const QJsonArray data{read["pane"], read["revision"], read["columns"], row};
        // Page scripts are disabled. Use the isolated application world and
        // text nodes; no row data enters HTML, a URL, or a command line.
        page.runJavaScript(QStringLiteral(R"JS((([pane, revision, columns, row]) => {
            document.querySelector('#source').textContent = `SHARED ROW  /  ${pane}  /  REV ${revision}`;
            document.querySelector('h1').textContent = row[0];
            for (let i = 1; i < row.length; ++i) {
                const field = document.createElement('div');
                const label = document.createElement('dt'), value = document.createElement('dd');
                label.textContent = columns[i]; value.textContent = row[i];
                field.append(label, value); document.querySelector('dl').append(field);
            }
        })(%1))JS").arg(QString::fromUtf8(QJsonDocument(data).toJson(QJsonDocument::Compact))), QWebEngineScript::ApplicationWorld);
        active = true;
        setProperty("state", "ready");
    }

    QByteArray pack() const {
        const QJsonObject host{{"files", QJsonObject{{"mode", "ReadOnly"}}},
                               {"bash", QJsonObject{{"mode", "ReadOnly"}, {"network_mode", "disabled"}}}};
        QJsonObject tools{{"tools_id", "local"}, {"host", host}};
        if (retired) tools.insert("enable_bash", true);
        const QJsonObject context{{"context_id", row.at(0).toString().toLower().replace(' ', '-')},
                                  {"tools_id", "local"},
                                  {"system_prompt", "Review this trail record: " + QString::fromUtf8(QJsonDocument(row).toJson(QJsonDocument::Compact))}};
        const QJsonObject config{{"node", QJsonObject{{"node_did", "did:key:zguest"}, {"enabled", true}}},
                                 {"tools", QJsonArray{tools}}, {"contexts", QJsonArray{context}}};
        return QJsonDocument(config).toJson(QJsonDocument::Compact);
    }

    void result(const char *state, QString title, QString detail) {
        const QJsonArray data{title, detail, state};
        page.runJavaScript(QStringLiteral(R"JS((([title, detail, state]) => {
            document.querySelector('nav').setAttribute('aria-busy', state === 'running');
            document.querySelector('output').dataset.warn = state === 'invalid' || state === 'failed';
            document.querySelector('output strong').textContent = title;
            document.querySelector('#detail').textContent = detail;
        })(%1))JS").arg(QString::fromUtf8(QJsonDocument(data).toJson(QJsonDocument::Compact))), QWebEngineScript::ApplicationWorld);
        setProperty("state", state);
    }

    void check(bool legacy) {
        if (cli.state() != QProcess::NotRunning) return;
        retired = legacy;
        result("running", "Checking with Gents…", retired ? "Retired field" : "Current pack");
        // stdin becomes a private, read-only manifest, never a workspace
        // file. Verify the actual bind mount, not a path reopened after a hash.
        static const QString command = QStringLiteral(
            "echo 'edc72d85f5a1bb1923fc0eca09077a1d9fd92b491e5e42ecb445546c0d882f72  /gents' | "
            "sha256sum --status -c - || exit 125; exec /gents config validate --root /config");
        deadline.start(10000);
        cli.start("/usr/bin/bwrap", {"--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--setenv", "HOME", "/tmp", "--setenv", "PATH", "/usr/bin", "--ro-bind", "/usr", "/usr",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib", "/lib64", "--dev", "/dev",
            "--proc", "/proc", "--tmpfs", "/tmp", "--ro-bind", executable, "/gents",
            "--ro-bind-data", "0", "/config/pack_config.json", "--chdir", "/tmp", "/usr/bin/sh", "-c", command});
        cli.write(pack());
        cli.closeWriteChannel();
    }

    void finished(int code, QProcess::ExitStatus exit) {
        if (!active) return;
        const bool normal = deadline.isActive() && exit == QProcess::NormalExit;
        deadline.stop();
        const auto reply = QJsonDocument::fromJson(cli.readAllStandardOutput()).object();
        const auto counts = reply["counts"].toObject();
        const auto status = reply["status"].toString(), scope = reply["validation_scope"].toString();
        const auto error = reply["errors"].toArray().at(0).toString().section(',', 0, 0);
        const int contexts = counts["contexts"].toInt(), tools = counts["tools"].toInt();
        const auto title = QString("%1 · %2 · exit %3").arg(status, scope).arg(code);
        if (normal && scope == "offline_shape" && !retired && code == 0 && status == "validated" && contexts == 1 && tools == 1)
            result("valid", title, QString("Current pack · %1 context · %2 tool").arg(contexts).arg(tools));
        else if (normal && scope == "offline_shape" && retired && code == 1 && status == "invalid" && error.contains("unknown field `enable_bash`"))
            result("invalid", title, error);
        else
            result("failed", "Gents check failed", code == 125 ? "Gents SHA-256 mismatch." : "Check the sandbox and Gents installation.");
    }

public:
    ReviewView(QString gentsExecutable, QJsonObject approvedRead, QWidget *parent)
        : QWidget(parent), executable(std::move(gentsExecutable)) {
        setProperty("state", "loading");
        auto *layout = new QVBoxLayout(this);
        layout->setContentsMargins(0, 0, 0, 0);
        layout->addWidget(&web);
        setFocusProxy(&web);
        web.setContextMenuPolicy(Qt::NoContextMenu);
        web.setAcceptDrops(false);
        profile.setUrlRequestInterceptor(&network);
        page.setBackgroundColor(QColor("#101513"));
        for (auto setting : {QWebEngineSettings::JavascriptEnabled, QWebEngineSettings::LocalStorageEnabled,
                             QWebEngineSettings::LocalContentCanAccessFileUrls, QWebEngineSettings::LocalContentCanAccessRemoteUrls,
                             QWebEngineSettings::NavigateOnDropEnabled, QWebEngineSettings::DnsPrefetchEnabled})
            page.settings()->setAttribute(setting, false);
        connect(&page, &QWebEnginePage::loadFinished, this, [this, read = std::move(approvedRead)](bool ok) {
            loaded(ok, read);
        }, Qt::SingleShotConnection);
        connect(&page, &QWebEnginePage::renderProcessTerminated, this, [this] {
            stop("lost", "Review renderer stopped. Share a row again to start a new review.");
        });
        deadline.setSingleShot(true);
        connect(&deadline, &QTimer::timeout, &cli, &QProcess::kill);
        connect(&cli, &QProcess::finished, this, &ReviewView::finished);
        connect(&cli, &QProcess::errorOccurred, this, [this](QProcess::ProcessError error) {
            if (active && error == QProcess::FailedToStart) {
                deadline.stop();
                result("failed", "Cannot start sandbox", "Install Bubblewrap to validate a pack.");
            }
        });
        page.setHtml(QString::fromUtf8(document));
    }

    ~ReviewView() override {
        if (cli.state() != QProcess::NotRunning) {
            active = false;
            cli.kill();
            cli.waitForFinished();
        }
    }
};

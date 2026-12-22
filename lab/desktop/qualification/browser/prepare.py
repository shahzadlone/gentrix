"""Build lab-only extensions in a scratch directory; leave all integrated sources intact."""

import shutil
import subprocess
import sys
from pathlib import Path

D = Path(__file__).resolve().parents[2]
I = D / "integrated"
out, sdk = map(Path, sys.argv[1:])


def replace(file, before, after):
    text = file.read_text()
    if text.count(before) != 1:
        raise ValueError(f"Update lab extension for {file.name}: {before!r}")
    file.write_text(text.replace(before, after))


# The host assigns monotonically numbered names in a fresh, private directory.
# Only Work saves; neither page gets a host bridge or selects a destination.
electron = out / "electron"
shutil.copytree(I / "electron", electron)
replace(
    electron / "main.cjs",
    "      page.on(name, event => event.preventDefault());",
    """      page.on(name, event => {
        if (name === 'will-frame-navigate' && event.isMainFrame &&
            event.url === page.getURL() && event.url.startsWith(TRIAL_URL + '/')) return;
        event.preventDefault();
      });""",
)
replace(
    electron / "main.cjs",
    "profile.on('will-download', event => event.preventDefault());\n    return attach({ session: profile });",
    """let next = 0;
    profile.on('will-download', (event, item) => {
      if (name !== 'work') return event.preventDefault();
      item.setSavePath(join(TRIAL_DIR, `export-${++next}.txt`));
      if (next === 3) item.on('updated', () => {
        const n = item.getReceivedBytes();
        if (n > 0 && n < item.getTotalBytes()) {
          console.error('LAB_CANCEL', n);
          item.cancel();
        }
      });
    });
    const view = attach({ session: profile });
    if (name === 'work') view.webContents.on('before-input-event', (event, input) => {
      if (input.type === 'keyDown' && input.key === 'F8') {
        event.preventDefault();
        view.webContents.openDevTools({ mode: 'detach' });
      }
    });
    return view;""",
)

qt = out / "qt"
shutil.copytree(I / "qt", qt)
replace(
    qt / "trial.pro",
    "brand.files = ../../../../design/marks/weave.png\nbrand.base = ../../../../design/marks",
    "brand.files = weave.png",
)
shutil.copy(D.parents[1] / "design/marks/weave.png", qt)
replace(
    qt / "Main.qml",
    "            profile = session",
    """            profile = session
            let next = 0
            session.downloadRequested.connect(request => {
                if (guest.route !== "work") { request.cancel(); return }
                request.downloadDirectory = root.directory
                request.downloadFileName = "export-" + (++next) + ".txt"
                if (next === 3) request.receivedBytesChanged.connect(() => {
                    const n = request.receivedBytes
                    if (n > 0 && n < request.totalBytes) {
                        root.host.report("LAB_CANCEL " + n)
                        request.cancel()
                    }
                })
                request.accept()
            })""",
)
replace(
    qt / "Main.qml",
    "        id: guest\n        required property string route",
    """        id: guest
        required property string route
        Shortcut {
            sequence: "F8"
            enabled: guest.route === "work"
            onActivated: {
                inspector.show()
                tools.inspectedView = guest
                inspector.requestActivate()
            }
        }
        Window {
            id: inspector
            title: "Work inspector"
            x: 0; y: 0; width: 1000; height: 670
            WebEngineView { id: tools; anchors.fill: parent }
        }""",
)

cef = out / "cef"
cef.mkdir()
for name in ["sidecar.cc", "build.sh", "texture.h", "accessibility.h"]:
    shutil.copy(D / "cef" / name, cef)
source = cef / "sidecar.cc"
replace(
    source,
    "    Client client{this};",
    """    Client client{this}, tools{this};
    using Permission = Handler<cef_permission_handler_t>;
    Permission permission{this};
    int sequence = 0;""",
)
replace(
    source,
    "        client.api.get_render_handler = [](cef_client_t* c) {",
    """        client.api.get_permission_handler = [](cef_client_t* c) {
            return Client::get(c)->permission.retain();
        };
        permission.api.on_show_permission_prompt = [](cef_permission_handler_t*, cef_browser_t* b,
                uint64_t, const cef_string_t*, uint32_t, cef_permission_prompt_callback_t* cb) -> int {
            fprintf(stderr, "LAB_DENY\\n");
            cb->cont(cb, CEF_PERMISSION_RESULT_DENY);
            cb->base.release(&cb->base);
            b->base.release(&b->base);
            return 1;
        };
        client.api.get_render_handler = [](cef_client_t* c) {""",
)
replace(source, 'download_path = dir + "/release.txt";', 'download_path = dir + "/export-";')
replace(
    source,
    "        life.api.on_after_created = [](cef_life_span_handler_t* l, cef_browser_t* b) {",
    """        downloads.api.on_download_updated = [](cef_download_handler_t*, cef_browser_t* b,
                cef_download_item_t* item, cef_download_item_callback_t* cb) {
            auto bytes = item->get_received_bytes(item);
            auto total = item->get_total_bytes(item);
            if (item->is_in_progress(item) && total == 524288 && bytes > 0 && bytes < total) {
                fprintf(stderr, "LAB_CANCEL %ld\\n", long(bytes));
                cb->cancel(cb);
            }
            cb->base.release(&cb->base);
            item->base.release(&item->base);
            b->base.release(&b->base);
        };
        life.api.on_after_created = [](cef_life_span_handler_t* l, cef_browser_t* b) {""",
)
replace(
    source,
    "set_string(path, Download::get(self)->download_path);",
    """auto* p = Download::get(self);
            set_string(path, p->download_path + std::to_string(++p->sequence) + ".txt");""",
)
# Opt in through a host-only file and a click in Work's top margin. No listener.
replace(
    source,
    "            host->close_browser(host, 1);",
    """            if (host->has_dev_tools(host)) host->close_dev_tools(host);
            host->close_browser(host, 1);""",
)
replace(
    source,
    "            host->set_focus(host, 1);",
    """            if (p.name == "work" && mouse.x < 32 && mouse.y < 32 && unlink("inspect-work") == 0) {
                cef_window_info_t window{};
                window.size = sizeof window;
                window.bounds = {0, 0, 1000, 670};
                cef_browser_settings_t settings{};
                settings.size = sizeof settings;
                host->show_dev_tools(host, &window, p.tools.retain(), &settings, nullptr);
                continue;
            }
            host->set_focus(host, 1);""",
)
subprocess.run(["qmake6", "trial.pro"], cwd=qt, check=True)
subprocess.run(["make", "-j2"], cwd=qt, check=True)
subprocess.run(["sh", str(cef / "build.sh"), str(sdk), str(out / "host")], check=True)

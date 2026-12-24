"""Build an instrumented CEF host only for the local browser and Spaces studies."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
scratch = Path(sys.argv[1]).resolve()
source = scratch / "source"
source.mkdir(parents=True)
for name in ("sidecar.cc", "build.sh", "texture.h", "accessibility.h"):
    shutil.copy(HERE.parents[1] / "cef" / name, source)
shutil.copy(HERE / "fixture.h", source)
sidecar = source / "sidecar.cc"
text = sidecar.read_text()


def change(old, new):
    global text
    if text.count(old) != 1:
        raise ValueError(f"Expected one occurrence: {old}")
    text = text.replace(old, new)


change('#include "texture.h"', '#include "texture.h"\n#include "fixture.h"')
change("Render::get(r)->width, 480", "Render::get(r)->width, workspace ? 960 : 480")
change('set_string(url, origin + "/" + name);', "set_string(url, origin);")
change(
    'download_path = dir + "/release.txt";',
    """if (workspace) width = 1280;
        download_path = dir + (name == "work" ? "/0.bin" : "/1.bin");""",
)
change('return Download::get(self)->name == "work";', "return !workspace && Download::get(self);")
change(
    "Download downloads{this};",
    """Download downloads{this};
    using Load = Handler<cef_load_handler_t>;
    Load loading{this};""",
)
change(
    "downloads.api.can_download =",
    r"""client.api.get_load_handler = [](cef_client_t* c) { return Client::get(c)->loading.retain(); };
        loading.api.on_load_end = [](cef_load_handler_t* self, cef_browser_t* b, cef_frame_t* frame, int status) {
            if (status == 200 && frame->is_main(frame))
                fprintf(events, "[\"load\",%d]\n", Load::get(self)->name == "review");
            frame->base.release(&frame->base);
            b->base.release(&b->base);
        };
        downloads.api.on_download_updated = [](cef_download_handler_t* self, cef_browser_t* b,
                cef_download_item_t* item, cef_download_item_callback_t* cb) {
            if (item->is_complete(item))
                fprintf(events, "[\"file\",%d,\"completed\"]\n", Download::get(self)->name == "review");
            cb->base.release(&cb->base);
            item->base.release(&item->base);
            b->base.release(&b->base);
        };
        downloads.api.can_download =""",
)
change(
    "if (id == 1 && success && result)",
    """if (id >= 10) {
                fprintf(events, "[%d,%d,%.*s]\\n", id, success, int(size), static_cast<const char*>(result));
            } else if (id == 1 && success && result)""",
)
change(
    "page->lost = true;",
    """page->lost = true;
            fprintf(events, "[\\"lost\\",%d,%d]\\n", page->name == "review", int(status));""",
)
change(
    "} else if (p.lost) {",
    """} else if (fixture_command(p, line)) {
            continue;
        } else if (p.lost) {""",
)
change(
    "int opened = 0;",
    """int opened = 0;
    workspace = fixture_url.ends_with("/spaces.html#desk");
    auto controller = observe(profile_dir, post);""",
)
change(
    "if (!p.create(profile_dir, fixture_url)) break;",
    """if (workspace && opened) break;
                if (!p.create(profile_dir, fixture_url)) break;""",
)
change("if (opened != 2)", "if (opened != (workspace ? 1 : 2))")
change(
    "    cef_shutdown();",
    """    if (controller.joinable()) {
        shutdown(fileno(events), SHUT_RDWR);
        controller.join();
        fclose(events);
    }
    cef_shutdown();""",
)
sidecar.write_text(text)
subprocess.run(["sh", source / "build.sh", os.environ["CEF_ROOT"], scratch / "host"], check=True)

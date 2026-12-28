"""Two ordinary HTTP documents. No host bridge or automation channel."""

from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread


PAGE = """<!doctype html>
<meta charset=utf-8>
<link rel=icon href="data:,">
<style>
* { box-sizing:border-box }
body { margin:0; padding:32px; background:#eff2e9; color:#203e36; font:16px/1.5 sans-serif }
header { height:44px; font-size:13px; font-weight:bold; letter-spacing:2px; color:#436359 }
h1 { margin:0; font:34px/44px serif; height:64px }
a, input { display:block; width:100%; height:58px; font-size:22px; border-radius:8px; padding:10px 16px }
a { background:#245542; color:white; text-decoration:none }
input { border:1px solid #436359; color:#203e36 }
input:focus { outline:3px solid #5ba47c }
section { border-top:1px solid #b7cabb; margin-top:36px; padding-top:20px }
small { display:block; margin-top:12px; color:#496960 }
svg { margin:30px 0 12px; background:#dde9df; border-radius:8px; width:100% }
</style>
<header>CASCADE FIELD NOTES</header>
<main>__CONTENT__</main>
<svg viewBox="0 0 460 180" aria-label="Elevation profile">
<path fill="#91bea6" d="M0 112L50 56 82 62 109 51 155 104 211 82 277 15 356 94 398 55 460 91V180H0Z"/>
<path fill="#477360" d="M0 90L78 123 137 87 206 145 302 75 373 117 413 100 460 124V180H0Z"/>
<path stroke="#eff2e9" stroke-width="4" stroke-linejoin="round" fill="none" d="M0 165L48 142 91 148 142 97 180 107 230 65 277 28 334 79 407 136 460 154"/>
</svg>
<small>Local field guide &nbsp; / &nbsp; North Cascades</small>
<script>
function dimensions() {
    document.title = location.pathname + ' ' + innerWidth + 'x' + innerHeight;
}
addEventListener('resize', dimensions);
dimensions();
</script>"""

CONTENT = {
    "/": """<h1>Choose a route</h1><a href="/maple">Maple Pass &nbsp; →</a>
    <section>Open the route to compare trail notes and prepare a draft.</section>""",
    "/maple": """<h1>Maple Pass</h1><input aria-label="Field note" placeholder="Add a field note">
    <small>Draft only · not saved to disk</small>
    <section>Loop &nbsp; / &nbsp; 7.2 miles<br>Elevation gain &nbsp; / &nbsp; 2,000 ft</section>""",
}


class Guide(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path not in CONTENT:
            self.send_error(404)
            return
        body = PAGE.replace("__CONTENT__", CONTENT[self.path]).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)


@contextmanager
def guide():
    with ThreadingHTTPServer(("127.0.0.1", 0), Guide) as server:
        thread = Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/"
        finally:
            server.shutdown()
            thread.join()

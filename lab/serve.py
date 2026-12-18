"""Serve the working copy locally for design reviews without caching its assets."""
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class StudyHandler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('port', type=int, nargs='?', default=8080)
    handler = partial(StudyHandler, directory=Path(__file__).resolve().parents[1])
    with ThreadingHTTPServer(('127.0.0.1', parser.parse_args().port), handler) as server:
        print(f'http://localhost:{server.server_port}/design/spaces.html', flush=True)
        server.serve_forever()

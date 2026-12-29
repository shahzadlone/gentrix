"""Expose rc8's mailbox tool and constrain the pinned model's decoding, not its responses."""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import subprocess as sp
import threading


def configure(desk, cli, endpoint):
    root = desk.root / 'config'

    def config(command):
        sp.run([cli, 'config', command, '--root', root, '--graphql', endpoint], cwd=desk.root, env=desk.env,
               stdin=sp.DEVNULL, stdout=sp.DEVNULL, check=True, timeout=12)

    config('export')
    path = root / 'pack_config.json'
    pack = json.loads(path.read_text())
    mailbox = dict(notification=dict(identity=dict(mode='event'), kind='flag', action='ack'),
                   tool_name='mailbox', collection='MailboxItem',
                   description='Manage mailbox items (file notifications, ask questions, list, get, update, dismiss, '
                               'delete) using the configured policy; runtime stamps ownership and provenance.',
                   fields=[dict(name=n, required=n == 'title') for n in ['title', 'summary', 'payload']])
    pack['datastore_tool_surfaces'] = [dict(surface_id='review', node_did=pack['agents'][0]['node_did'],
                                           entries=[mailbox])]
    tools, = [t for t in pack['tools'] if t['tools_id'] == pack['contexts'][0]['tools_id']]
    tools['datastore']['datastore_tool_surface_ids'] = ['review']
    pack['inference_backends'][0]['endpoint'] = 'http://127.0.0.1:8081/v1'
    path.write_text(json.dumps(pack))
    config('apply')


def schema(value):
    if isinstance(value, dict):
        return dict(type='object', properties={k: schema(v) for k, v in value.items()},
                    required=list(value), additionalProperties=False)
    if isinstance(value, list) and len(value) == 1:
        return dict(type='array', items=schema(value[0]), minItems=1, maxItems=1)
    return dict(enum=[value])


class Inference(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.forward(None)

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        tools = request.pop('tools', [])
        message = request['messages'][-1]
        request.update(temperature=0, max_tokens=16, tool_choice='none')
        if message['role'] == 'user' and tools and 'mailbox' in message['content']:
            mailbox, = [t for t in tools if t['function']['name'] == 'mailbox']
            mailbox['function']['parameters'] = self.server.ask_schema
            request.update(tools=[mailbox], tool_choice='required', parallel_tool_calls=False, max_tokens=120)
        self.forward(json.dumps(request))

    def forward(self, body):
        conn = HTTPConnection('127.0.0.1', 8080, timeout=25)
        try:
            conn.request(self.command, self.path, body, {'Content-Type': 'application/json'})
            response = conn.getresponse()
            self.send_response(response.status)
            self.send_header('Content-Type', response.getheader('Content-Type'))
            self.end_headers()
            while chunk := response.read1(65536):
                self.wfile.write(chunk)
        finally:
            conn.close()


def start(desk, cli, endpoint, question):
    configure(desk, cli, endpoint)
    server = ThreadingHTTPServer(('127.0.0.1', 8081), Inference)
    desk.addCleanup(server.server_close)
    server.ask_schema = schema(dict(argv=['ask'], options=dict(title='Local review', question=question)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    desk.addCleanup(server.shutdown)
    desk.running_agent()

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener


def request_json(base, path, body=None):
    data = None if body is None else json.dumps(body).encode('utf-8')
    request = Request(base + path, data=data, headers={'Content-Type': 'application/json'})
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(request, timeout=16) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        with exc:
            return exc.code, json.load(exc)


class RunningServer:
    def __init__(self, server):
        self.server = server
        self.url = f'http://127.0.0.1:{server.server_address[1]}'
        self.thread = threading.Thread(target=server.serve_forever,
                                       kwargs={'poll_interval': 0.05}, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()


class DeliveryGate:
    def __init__(self, phase, drop_reply):
        self.phase = phase
        self.drop_reply = drop_reply
        self.arrived = threading.Event()
        self.release = threading.Event()
        self.command = None
        self.press_response = None

    def wait(self):
        if not self.arrived.wait(6):
            raise AssertionError('touchup delivery did not reach the gate')
        return self

    def stop_here(self):
        self.arrived.set()
        return self.release.wait(9)


class RelayHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def do_GET(self):
        relay = self.server.relay
        if relay.hide_evidence.is_set() and self.path.startswith('/evidence/'):
            self.close_connection = True
            return
        self.send_json(*request_json(relay.press_url, self.path))

    def do_POST(self):
        relay = self.server.relay
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        gate = relay.take_gate() if self.path == '/impress' and body.get('kind') == 'touchup' else None
        if gate:
            gate.command = body
            if gate.phase == 'before' and not gate.stop_here():
                self.send_json(503, {'error': 'gate_timed_out'})
                return
        result = request_json(relay.press_url, self.path, body)
        if gate:
            gate.press_response = result
            if gate.phase == 'after' and not gate.stop_here():
                self.send_json(503, {'error': 'gate_timed_out'})
                return
            if gate.drop_reply:
                self.close_connection = True
                return
        self.send_json(*result)

    def send_json(self, code, body):
        data = json.dumps(body).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class DeliveryRelay:
    def __init__(self, press_url):
        self.press_url = press_url
        self.hide_evidence = threading.Event()
        self.lock = threading.Lock()
        self.waiting_gate = None
        self.gates = []
        server = ThreadingHTTPServer(('127.0.0.1', 0), RelayHandler)
        server.relay = self
        self.running = RunningServer(server)
        self.url = self.running.url

    def arm(self, phase, *, drop_reply=False):
        if phase not in ('before', 'after'):
            raise ValueError('gate must be before or after forwarding')
        with self.lock:
            if self.waiting_gate is not None:
                raise AssertionError('a gate is already armed')
            gate = DeliveryGate(phase, drop_reply)
            self.waiting_gate = gate
            self.gates.append(gate)
            return gate

    def take_gate(self):
        with self.lock:
            gate = self.waiting_gate
            self.waiting_gate = None
            return gate

    def close(self):
        with self.lock:
            for gate in self.gates:
                gate.release.set()
        self.running.close()

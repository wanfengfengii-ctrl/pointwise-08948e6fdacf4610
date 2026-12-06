import json
import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from orders.http import serve_workshop
from press.http import serve_press
from tests.relay import DeliveryRelay, RunningServer, request_json


class Workshop:
    def __init__(self, directory):
        self.directory = Path(directory)
        self._running = None
        self.reopen()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self._running is not None:
            self._running.close()
            self._running = None

    def reopen(self):
        self.close()
        with ExitStack() as cleanup:
            self.press = RunningServer(serve_press(self.directory / 'press.sqlite', 0))
            cleanup.callback(self.press.close)
            self.relay = DeliveryRelay(self.press.url)
            cleanup.callback(self.relay.close)
            self.workshop = RunningServer(serve_workshop(self.directory / 'workshop.sqlite', 0, self.relay.url))
            cleanup.callback(self.workshop.close)
            self._running = cleanup.pop_all()

    @staticmethod
    def _checked(response, path, expected):
        code, data = response
        if code != expected:
            raise AssertionError(f'{path}: expected HTTP {expected}, got {code} {data!r}')
        return data

    def post(self, path, body, expected=200):
        return self._checked(request_json(self.workshop.url, path, body), path, expected)

    def get(self, path, expected=200, **query):
        if query:
            path += '?' + urlencode(query)
        return self._checked(request_json(self.workshop.url, path), path, expected)

    def press_request(self, path, body=None, **query):
        if query:
            path += '?' + urlencode(query)
        return self._checked(request_json(self.press.url, path, body), path, 200)

    def facts(self, order_id='O1', paper_id='P1'):
        return self.press_request('/evidence/sheet', order_id=order_id, paper_id=paper_id)['receipts']

    def load(self, face, turn, paper_id='P1'):
        return self.post('/load', {'paper_id': paper_id, 'face': face, 'turn': turn})

    def ordinary(self, face, request_id, expected=200, order_id='O1'):
        return self.post('/impress', {'request_id': request_id, 'order_id': order_id, 'face': face}, expected)

    def touch(self, request_id='R1', expected=200, touchup_id='T1'):
        return self.post('/impress', {'request_id': request_id, 'touchup_id': touchup_id}, expected)


def sample():
    path = Path(__file__).resolve().parents[1] / 'samples' / 'day.json'
    return json.loads(path.read_text(encoding='utf-8'))


def prepare(site, proof=None):
    data = sample()
    site.post('/proof', data['proof'] if proof is None else proof)
    return site.post('/sheet', data['sheet'])


def ready_for_touchup(site):
    prepare(site)
    site.load('front', 90)
    site.ordinary('front', 'F1')
    site.load('back', 0)
    return site.post('/touchup', sample()['touchup'])


def emit_scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    record = {'case_id': case_id, 'input': inputs, 'expected': expected, 'actual': actual,
              'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
              'code_paths': code_paths, 'oracle': oracle}
    print('POINTWISE_SCENARIO ' + json.dumps(record, ensure_ascii=False, sort_keys=True), flush=True)


class WorkshopTestCase(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.site = self.enterContext(Workshop(directory))

    def touch_facts(self):
        return [fact for fact in self.site.facts() if fact['kind'] == 'touchup']

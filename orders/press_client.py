import json
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from wire import Conflict, Unavailable, pack


class PressClient:
    def __init__(self, base_url, timeout=12):
        address = urlsplit(base_url)
        if (address.scheme != 'http' or address.hostname != '127.0.0.1' or not address.port
                or address.username is not None or address.path not in ('', '/')
                or address.query or address.fragment):
            raise ValueError('press_url_must_be_ipv4_loopback_http')
        self.base_url = f'http://127.0.0.1:{address.port}'
        self.timeout = timeout

    def _request(self, path, body=None, **query):
        if query:
            path += '?' + urlencode(query)
        data = None if body is None else pack(body).encode('utf-8')
        request = Request(self.base_url + path, data=data,
                          headers={'Content-Type': 'application/json'})
        opener = build_opener(ProxyHandler({}))
        try:
            with opener.open(request, timeout=self.timeout) as response:
                result = json.load(response)
        except HTTPError as exc:
            with exc:
                try:
                    error = json.load(exc)['error']
                except (ValueError, TypeError, KeyError, OSError, HTTPException):
                    error = 'press_http_error'
            if exc.code == 409:
                raise Conflict(error) from exc
            if exc.code == 400:
                raise ValueError(error) from exc
            raise Unavailable('press_unavailable') from exc
        except (OSError, HTTPException, ValueError) as exc:
            raise Unavailable('press_unavailable') from exc
        if not isinstance(result, dict):
            raise Unavailable('invalid_press_response')
        return result

    def load_paper(self, paper_id, face, turn):
        return self._request('/load', {'paper_id': paper_id, 'face': face, 'turn': turn})

    def query_loading(self):
        return self._request('/load')

    def submit_impression(self, command):
        return self._request('/impress', command)

    def query_attempt(self, attempt_id):
        return self._request('/evidence/attempt', attempt_id=attempt_id)['outcome']

    def query_touchup_evidence(self, touchup_id):
        return self._request('/evidence/touchup', touchup_id=touchup_id)['receipt']

    def query_sheet_bundle(self, order_id, paper_id):
        return self._request('/evidence/sheet', order_id=order_id, paper_id=paper_id)

    def query_sheet_evidence(self, order_id, paper_id):
        return self.query_sheet_bundle(order_id, paper_id)['receipts']

    def register_pilot_sheet(self, order_id, paper_id, edition_id, faces):
        return self._request('/pilot-sheet', {
            'order_id': order_id, 'paper_id': paper_id,
            'edition_id': edition_id, 'faces': faces})

    def cutover_delivery(self, delivery_id, order_id):
        return self._request('/cutover', {
            'delivery_id': delivery_id, 'order_id': order_id})

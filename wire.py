import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


class Conflict(ValueError):
    pass


class Unavailable(RuntimeError):
    pass


def identifier(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('invalid_' + field)
    return value


def positive_id(value, field):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError('invalid_' + field)
    return value


def pack(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'))


def connect(database):
    db = sqlite3.connect(database, timeout=10)
    db.execute('PRAGMA foreign_keys = ON')
    return db


def one_query(query, name):
    values = query.get(name, [])
    if len(values) != 1:
        raise ValueError('invalid_' + name)
    return identifier(values[0], name)


class JsonHandler(BaseHTTPRequestHandler):
    def handle_json(self, method):
        try:
            target = urlsplit(self.path)
            query = parse_qs(target.query, keep_blank_values=True)
            body = self.read_object() if method == 'POST' else {}
            status, result = self.dispatch(method, target.path, query, body)
        except Conflict as exc:
            status, result = 409, {'error': str(exc)}
        except KeyError as exc:
            status, result = 404, {'error': str(exc.args[0])}
        except ValueError as exc:
            status, result = 400, {'error': str(exc)}
        except Unavailable as exc:
            status, result = 503, {'error': str(exc)}
        payload = pack(result).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            # A disconnected caller can recover any already committed result.
            return

    def read_object(self):
        length = int(self.headers.get('Content-Length', '0'))
        if not 1 <= length <= 1_048_576:
            raise ValueError('invalid_content_length')
        try:
            value = json.loads(self.rfile.read(length))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError('invalid_json') from exc
        if not isinstance(value, dict):
            raise ValueError('expected_json_object')
        return value

    def log_message(self, format, *args):
        return


def local_server(port, handler, database):
    server = ThreadingHTTPServer(('127.0.0.1', port), handler)
    server.database = database
    return server

import json
from dataclasses import dataclass

from press.loading import Loading, get_loading
from proof.layout import Cell, parse_cell
from wire import pack


@dataclass(frozen=True)
class PressReceipt:
    impression_id: int
    attempt_id: int
    request_id: str
    kind: str
    order_id: str
    touchup_id: str | None
    loading: Loading
    width: int
    height: int
    table_cells: tuple[Cell, ...]

    def as_dict(self):
        return {**self.loading.as_dict(), 'impression_id': self.impression_id,
                'attempt_id': self.attempt_id, 'request_id': self.request_id, 'kind': self.kind,
                'order_id': self.order_id, 'touchup_id': self.touchup_id, 'width': self.width,
                'height': self.height, 'table_cells': [list(cell) for cell in self.table_cells]}


@dataclass(frozen=True)
class AttemptOutcome:
    fingerprint: str
    outcome: dict


def init_press_receipts(db):
    db.execute('''CREATE TABLE IF NOT EXISTS press_attempts (
        attempt_id INTEGER PRIMARY KEY, fingerprint TEXT NOT NULL, outcome TEXT NOT NULL
    )''')


def lookup_attempt(db, attempt_id):
    row = db.execute('SELECT fingerprint, outcome FROM press_attempts WHERE attempt_id = ?',
                     (attempt_id,)).fetchone()
    return AttemptOutcome(row[0], json.loads(row[1])) if row is not None else None


def save_attempt_outcome(db, attempt_id, fingerprint, outcome):
    db.execute('INSERT INTO press_attempts VALUES (?, ?, ?)', (attempt_id, fingerprint, pack(outcome)))


def _decode_receipt(db, row):
    if row is None:
        return None
    impression_id, attempt_id, request_id, kind, order_id, touchup_id, loading_id, width, height, cells = row
    return PressReceipt(impression_id, attempt_id, request_id, kind, order_id, touchup_id,
                        get_loading(db, loading_id), int(width), int(height),
                        tuple(map(parse_cell, json.loads(cells))))


_RECEIPT_FIELDS = '''i.impression_id, i.attempt_id, i.request_id, i.kind, i.order_id,
                     i.touchup_id, i.loading_id, i.width, i.height, i.table_cells'''


def receipt_for_impression(db, impression_id):
    row = db.execute(f'SELECT {_RECEIPT_FIELDS} FROM impressions i WHERE i.impression_id = ?',
                     (impression_id,)).fetchone()
    return _decode_receipt(db, row)


def read_touchup_evidence(db, touchup_id):
    row = db.execute(f'''SELECT {_RECEIPT_FIELDS} FROM impressions i
        WHERE i.touchup_id = ? ORDER BY i.impression_id LIMIT 1''', (touchup_id,)).fetchone()
    return _decode_receipt(db, row)


def read_request_evidence(db, request_id):
    row = db.execute(f'''SELECT {_RECEIPT_FIELDS} FROM impressions i
        WHERE i.request_id = ? AND i.touchup_id IS NULL''', (request_id,)).fetchone()
    return _decode_receipt(db, row)


def read_sheet_evidence(db, order_id, paper_id):
    rows = db.execute(f'''SELECT {_RECEIPT_FIELDS} FROM impressions i
        JOIN loadings l ON l.loading_id = i.loading_id
        WHERE i.order_id = ? AND l.paper_id = ? ORDER BY i.impression_id''',
        (order_id, paper_id)).fetchall()
    return tuple(_decode_receipt(db, row) for row in rows)

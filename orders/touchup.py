import json
from dataclasses import dataclass

from inspection.defects import require_open_defect
from inspection.recheck import inspect_sheet
from orders.issue import get_sheet_order
from proof.layout import Cell, parse_cell, require_face
from wire import Conflict, identifier, pack


@dataclass(frozen=True)
class TouchupOrder:
    touchup_id: str
    order_id: str
    paper_id: str
    face: str
    cell: Cell

    def as_dict(self):
        return {'touchup_id': self.touchup_id, 'order_id': self.order_id,
                'paper_id': self.paper_id, 'face': self.face, 'cell': list(self.cell)}


def init_touchup_orders(db):
    db.execute('''CREATE TABLE IF NOT EXISTS touchup_orders (
        touchup_id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES sheet_orders(order_id),
        paper_id TEXT NOT NULL, face TEXT NOT NULL, cell TEXT NOT NULL
    )''')


def _find_touchup(db, touchup_id):
    row = db.execute('SELECT order_id, paper_id, face, cell FROM touchup_orders WHERE touchup_id = ?',
                     (touchup_id,)).fetchone()
    if row is None:
        return None
    return TouchupOrder(touchup_id, *row[:3], parse_cell(json.loads(row[3])))


def get_touchup(db, touchup_id):
    order = _find_touchup(db, touchup_id)
    if order is None:
        raise KeyError('unknown_touchup')
    return order


def _reissue(existing, order_id, face, cell):
    if (existing.order_id, existing.face, existing.cell) != (order_id, face, cell):
        raise Conflict('touchup_id_conflict')
    return existing


def issue_touchup(db, press, body):
    touchup_id = identifier(body.get('touchup_id'), 'touchup_id')
    order_id = identifier(body.get('order_id'), 'order_id')
    face, cell = require_face(body.get('face')), parse_cell(body.get('cell'))
    existing = _find_touchup(db, touchup_id)
    if existing is not None:
        return _reissue(existing, order_id, face, cell)
    sheet = get_sheet_order(db, order_id)
    inspection = inspect_sheet(db, press, sheet)
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = _find_touchup(db, touchup_id)
        if existing is not None:
            return _reissue(existing, order_id, face, cell)
        defect = require_open_defect(inspection.defects, sheet.paper_id, face, cell)
        db.execute('INSERT INTO touchup_orders VALUES (?, ?, ?, ?, ?)',
                   (touchup_id, order_id, defect.paper_id, defect.face, pack(defect.cell)))
        return TouchupOrder(touchup_id, order_id, defect.paper_id, defect.face, defect.cell)

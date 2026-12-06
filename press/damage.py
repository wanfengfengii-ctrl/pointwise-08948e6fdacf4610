"""Single-cell paper damage registration on the press side.

A pilot paper may have at most one successful damage record.  The record
stores the highest impression id existing when the damage is committed
(``base_impression_id``); every impression at or below that boundary was
struck before the damage and loses its standing as an origin for the damaged
cell.  Only a later impression (id above the boundary) landing on that cell
restores effective coverage.
"""
import json

from inspection.faces import collect_face_coverage
from press.receipts import read_sheet_evidence
from proof.layout import parse_cell, require_face
from wire import Conflict, identifier


DAMAGE_PUBLIC_KEYS = ('damage_id', 'order_id', 'paper_id', 'face', 'cell')


def init_damages(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS damages (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        damage_id TEXT NOT NULL UNIQUE,
        order_id TEXT NOT NULL,
        paper_id TEXT NOT NULL,
        face TEXT NOT NULL CHECK (face IN ('front', 'back')),
        cell_x INTEGER NOT NULL,
        cell_y INTEGER NOT NULL,
        base_impression_id INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX IF NOT EXISTS damages_paper ON damages(paper_id);
    CREATE INDEX IF NOT EXISTS damages_order ON damages(order_id);''')


def _row_to_wire(row):
    damage_id, order_id, paper_id, face, cell_x, cell_y, base = row
    return {
        'damage_id': damage_id,
        'order_id': order_id,
        'paper_id': paper_id,
        'face': face,
        'cell': [cell_x, cell_y],
        'base_impression_id': base,
    }


def _row_to_public(row):
    wire = _row_to_wire(row)
    return {key: wire[key] for key in DAMAGE_PUBLIC_KEYS}


def find_damage(db, damage_id):
    row = db.execute('''SELECT damage_id, order_id, paper_id, face, cell_x, cell_y,
                              base_impression_id
                         FROM damages WHERE damage_id = ?''',
                     (damage_id,)).fetchone()
    return _row_to_wire(row) if row is not None else None


def list_sheet_damages(db, order_id, paper_id):
    rows = db.execute('''SELECT damage_id, order_id, paper_id, face, cell_x, cell_y,
                                base_impression_id
                           FROM damages
                          WHERE order_id = ? AND paper_id = ?
                          ORDER BY seq''', (order_id, paper_id)).fetchall()
    return [_row_to_wire(row) for row in rows]


def find_paper_cutoff(db, paper_id):
    return db.execute('''SELECT order_id, delivery_id FROM delivery_cutoffs
                          WHERE paper_id = ?''', (paper_id,)).fetchone()


def parse_damage_body(body):
    if not isinstance(body, dict):
        raise ValueError('expected_json_object')
    damage_id = identifier(body.get('damage_id'), 'damage_id')
    order_id = identifier(body.get('order_id'), 'order_id')
    paper_id = identifier(body.get('paper_id'), 'paper_id')
    face = require_face(body.get('face'))
    cell = parse_cell(body.get('cell'))
    return damage_id, order_id, paper_id, face, cell


def register_damage(db, body):
    damage_id, order_id, paper_id, face, cell = parse_damage_body(body)
    cell_x, cell_y = cell
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = find_damage(db, damage_id)
        if existing is not None:
            same = (existing['order_id'] == order_id
                    and existing['paper_id'] == paper_id
                    and existing['face'] == face
                    and tuple(existing['cell']) == cell)
            if not same:
                raise Conflict('damage_id_conflict')
            return {key: existing[key] for key in DAMAGE_PUBLIC_KEYS}

        # Final delivery established first: the paper is locked for new damage.
        cutoff = find_paper_cutoff(db, paper_id)
        if cutoff is not None:
            raise Conflict('paper_finalized')

        # The workshop hands pilot sheet identities to the press at /sheet.
        sheet = db.execute('''SELECT paper_id FROM pilot_sheets WHERE order_id = ?''',
                           (order_id,)).fetchone()
        if sheet is None:
            raise KeyError('unknown_order')
        if sheet[0] != paper_id:
            raise Conflict('damage_order_paper_mismatch')

        prior = db.execute('''SELECT damage_id FROM damages WHERE paper_id = ? LIMIT 1''',
                           (paper_id,)).fetchone()
        if prior is not None:
            raise Conflict('damage_already_registered')

        # The target must be a cell with evidence that is currently valid.
        receipts = [receipt.as_dict()
                    for receipt in read_sheet_evidence(db, order_id, paper_id)]
        coverage = collect_face_coverage(order_id, paper_id, receipts)
        if cell not in coverage[face].cells:
            raise Conflict('damage_target_not_covered')

        base = db.execute('SELECT COALESCE(MAX(impression_id), 0) FROM impressions').fetchone()[0]
        db.execute('''INSERT INTO damages
            (damage_id, order_id, paper_id, face, cell_x, cell_y, base_impression_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)''',
            (damage_id, order_id, paper_id, face, cell_x, cell_y, base))
        recorded = find_damage(db, damage_id)
        return {key: recorded[key] for key in DAMAGE_PUBLIC_KEYS}

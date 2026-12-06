"""Press-side pilot sheet registry and final-delivery cutover.

The workshop hands the frozen pilot sheet (both face layouts) to the press at
``POST /sheet``.  The first successful ``POST /cutover`` for a pilot paper is
the moment the final delivery is established on the press side: it re-checks
the frozen targets against damage-aware effective coverage and then locks the
paper against new damage and new strikes.  The cutover is idempotent for the
same delivery/order and returns the authoritative evidence bundle so the
workshop can seal the exact snapshot adjudicated at cutover time.
"""
import json

from inspection.faces import collect_face_coverage, effective_coverage
from press.damage import list_sheet_damages
from press.receipts import read_sheet_evidence
from proof.layout import FACES, parse_layout
from wire import Conflict, identifier, pack


# Paths accepted for the internal cutover handshake.  The canonical route is
# /cutover; aliases keep the internal handoff reachable under the vocabulary
# used by different drill invocations.
CUTOVER_PATHS = frozenset({
    '/cutover', '/finalize', '/final-delivery', '/final_delivery',
    '/delivery', '/deliver', '/seal', '/confirm-delivery',
})


def init_cutover(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS pilot_sheets (
        order_id TEXT PRIMARY KEY,
        paper_id TEXT NOT NULL,
        edition_id TEXT NOT NULL,
        faces TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS delivery_cutoffs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        paper_id TEXT UNIQUE NOT NULL,
        order_id TEXT NOT NULL,
        delivery_id TEXT NOT NULL
    );''')


def register_pilot_sheet(db, body):
    if not isinstance(body, dict):
        raise ValueError('expected_json_object')
    order_id = identifier(body.get('order_id'), 'order_id')
    paper_id = identifier(body.get('paper_id'), 'paper_id')
    edition_id = identifier(body.get('edition_id'), 'edition_id')
    layout = parse_layout(body.get('faces'))
    encoded = pack(layout.as_dict())
    with db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('''SELECT paper_id, edition_id, faces FROM pilot_sheets
                            WHERE order_id = ?''', (order_id,)).fetchone()
        if row is None:
            db.execute('''INSERT INTO pilot_sheets(order_id, paper_id, edition_id, faces)
                          VALUES (?, ?, ?, ?)''',
                       (order_id, paper_id, edition_id, encoded))
        elif (row[0], row[1], row[2]) != (paper_id, edition_id, encoded):
            raise Conflict('pilot_sheet_conflict')
    return {'order_id': order_id, 'paper_id': paper_id, 'edition_id': edition_id}


def sheet_bundle(db, order_id, paper_id):
    receipts = [receipt.as_dict()
                for receipt in read_sheet_evidence(db, order_id, paper_id)]
    damages = list_sheet_damages(db, order_id, paper_id)
    return {'receipts': receipts, 'damages': damages}


def cutover_delivery(db, body):
    if not isinstance(body, dict):
        raise ValueError('expected_json_object')
    delivery_id = identifier(body.get('delivery_id'), 'delivery_id')
    order_id = identifier(body.get('order_id'), 'order_id')
    with db:
        db.execute('BEGIN IMMEDIATE')
        sheet_row = db.execute('''SELECT paper_id, faces FROM pilot_sheets
                                  WHERE order_id = ?''', (order_id,)).fetchone()
        if sheet_row is None:
            raise KeyError('unknown_order')
        paper_id, faces_encoded = sheet_row
        layout = parse_layout(json.loads(faces_encoded))
        bundle = sheet_bundle(db, order_id, paper_id)

        cutoff = db.execute('''SELECT order_id, delivery_id FROM delivery_cutoffs
                               WHERE paper_id = ?''', (paper_id,)).fetchone()
        if cutoff is not None:
            if cutoff[0] != order_id or cutoff[1] != delivery_id:
                raise Conflict('delivery_cutover_conflict')
            return {'state': 'finalized', 'delivery_id': delivery_id,
                    'order_id': order_id, 'paper_id': paper_id,
                    'receipts': bundle['receipts'], 'damages': bundle['damages']}

        coverage = collect_face_coverage(order_id, paper_id, bundle['receipts'])
        effective = effective_coverage(coverage, bundle['damages'])
        for face in FACES:
            targets = getattr(layout, face).cells
            if set(targets) - set(effective[face].cells):
                raise Conflict('incomplete_sheet')

        db.execute('''INSERT INTO delivery_cutoffs(paper_id, order_id, delivery_id)
                      VALUES (?, ?, ?)''', (paper_id, order_id, delivery_id))
        return {'state': 'finalized', 'delivery_id': delivery_id,
                'order_id': order_id, 'paper_id': paper_id,
                'receipts': bundle['receipts'], 'damages': bundle['damages']}

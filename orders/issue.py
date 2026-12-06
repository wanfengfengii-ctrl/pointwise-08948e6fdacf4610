import json
import sqlite3
from dataclasses import dataclass

from orders.requirements import FrozenRequirements, freeze_requirements
from proof.layout import parse_layout
from proof.revisions import get_edition
from wire import Conflict, identifier, pack


@dataclass(frozen=True)
class SheetOrder:
    order_id: str
    paper_id: str
    requirements: FrozenRequirements
    final_delivery: bool = False

    def as_dict(self):
        return {'order_id': self.order_id, 'paper_id': self.paper_id,
                'edition_id': self.requirements.edition_id, 'source': self.requirements.source,
                'faces': self.requirements.layout.as_dict()}


def init_sheet_orders(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS sheet_orders (
        order_id TEXT PRIMARY KEY, paper_id TEXT NOT NULL,
        edition_id TEXT NOT NULL REFERENCES editions(edition_id),
        source TEXT NOT NULL, faces TEXT NOT NULL,
        final_delivery INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX IF NOT EXISTS sheet_orders_paper ON sheet_orders(paper_id);''')
    # Databases created by the original build predate the pilot flag.
    columns = {row[1] for row in db.execute('PRAGMA table_info(sheet_orders)')}
    if 'final_delivery' not in columns:
        db.execute('ALTER TABLE sheet_orders ADD COLUMN final_delivery INTEGER NOT NULL DEFAULT 0')


def _row_to_sheet(row):
    order_id, paper_id, edition_id, source, faces, final_delivery = row
    return SheetOrder(order_id, paper_id,
                      FrozenRequirements(edition_id, source, parse_layout(json.loads(faces))),
                      bool(final_delivery))


def _find_sheet_order(db, order_id):
    row = db.execute('''SELECT order_id, paper_id, edition_id, source, faces, final_delivery
                        FROM sheet_orders WHERE order_id = ?''',
                     (order_id,)).fetchone()
    return _row_to_sheet(row) if row is not None else None


def _find_paper_order(db, paper_id):
    row = db.execute('''SELECT order_id, paper_id, edition_id, source, faces, final_delivery
                        FROM sheet_orders WHERE paper_id = ? ORDER BY rowid LIMIT 1''',
                     (paper_id,)).fetchone()
    return _row_to_sheet(row) if row is not None else None


def get_sheet_order(db, order_id):
    order = _find_sheet_order(db, order_id)
    if order is None:
        raise KeyError('unknown_order')
    return order


def is_known_paper(db, paper_id):
    return db.execute('SELECT 1 FROM sheet_orders WHERE paper_id = ? LIMIT 1',
                      (paper_id,)).fetchone() is not None


def parse_final_delivery(body):
    if 'final_delivery' not in body:
        return False
    value = body['final_delivery']
    # JSON booleans only: 1/0 and strings are field errors, not truthy flags.
    if type(value) is not bool:
        raise ValueError('invalid_final_delivery')
    return value


def issue_sheet(db, body, press=None):
    order_id = identifier(body.get('order_id'), 'order_id')
    paper_id = identifier(body.get('paper_id'), 'paper_id')
    edition_id = identifier(body.get('edition_id'), 'edition_id')
    pilot = parse_final_delivery(body)
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = _find_sheet_order(db, order_id)
        if existing is not None:
            if (existing.paper_id, existing.requirements.edition_id) != (paper_id, edition_id):
                raise Conflict('order_id_conflict')
            sheet = existing
        else:
            paper_order = _find_paper_order(db, paper_id)
            if pilot and paper_order is not None:
                # Enabling the pilot requires a brand-new paper with no sheet yet.
                raise Conflict('pilot_paper_already_sheeted')
            if not pilot and paper_order is not None and paper_order.final_delivery:
                # A pilot paper is configured with exactly one sheet order.
                raise Conflict('pilot_paper_order_conflict')
            requirements = freeze_requirements(get_edition(db, edition_id))
            db.execute('''INSERT INTO sheet_orders
                (order_id, paper_id, edition_id, source, faces, final_delivery)
                VALUES (?, ?, ?, ?, ?, ?)''',
                (order_id, paper_id, edition_id, requirements.source,
                 pack(requirements.layout.as_dict()), 1 if pilot else 0))
            sheet = SheetOrder(order_id, paper_id, requirements, pilot)
    # Hand the frozen pilot sheet to the press over HTTP; registration is
    # idempotent so same-number re-claims and restarts stay safe.
    if sheet.final_delivery and press is not None:
        press.register_pilot_sheet(order_id, paper_id, edition_id,
                                   sheet.requirements.layout.as_dict())
    return sheet

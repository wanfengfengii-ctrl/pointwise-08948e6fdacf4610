import json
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

    def as_dict(self):
        return {'order_id': self.order_id, 'paper_id': self.paper_id,
                'edition_id': self.requirements.edition_id, 'source': self.requirements.source,
                'faces': self.requirements.layout.as_dict()}


def init_sheet_orders(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS sheet_orders (
        order_id TEXT PRIMARY KEY, paper_id TEXT NOT NULL,
        edition_id TEXT NOT NULL REFERENCES editions(edition_id),
        source TEXT NOT NULL, faces TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS sheet_orders_paper ON sheet_orders(paper_id);''')


def _find_sheet_order(db, order_id):
    row = db.execute('SELECT paper_id, edition_id, source, faces FROM sheet_orders WHERE order_id = ?',
                     (order_id,)).fetchone()
    if row is None:
        return None
    paper_id, edition_id, source, faces = row
    return SheetOrder(order_id, paper_id, FrozenRequirements(edition_id, source,
                                                           parse_layout(json.loads(faces))))


def get_sheet_order(db, order_id):
    order = _find_sheet_order(db, order_id)
    if order is None:
        raise KeyError('unknown_order')
    return order


def is_known_paper(db, paper_id):
    return db.execute('SELECT 1 FROM sheet_orders WHERE paper_id = ? LIMIT 1',
                      (paper_id,)).fetchone() is not None


def issue_sheet(db, body):
    order_id = identifier(body.get('order_id'), 'order_id')
    paper_id = identifier(body.get('paper_id'), 'paper_id')
    edition_id = identifier(body.get('edition_id'), 'edition_id')
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = _find_sheet_order(db, order_id)
        if existing is not None:
            if (existing.paper_id, existing.requirements.edition_id) != (paper_id, edition_id):
                raise Conflict('order_id_conflict')
            return existing
        requirements = freeze_requirements(get_edition(db, edition_id))
        db.execute('INSERT INTO sheet_orders VALUES (?, ?, ?, ?, ?)',
                   (order_id, paper_id, edition_id, requirements.source,
                    pack(requirements.layout.as_dict())))
        return SheetOrder(order_id, paper_id, requirements)

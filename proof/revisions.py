import json
from dataclasses import dataclass

from proof.layout import SheetLayout, parse_layout
from wire import Conflict, pack


@dataclass(frozen=True)
class Edition:
    edition_id: str
    source: str
    layout: SheetLayout

    def as_dict(self):
        return {'edition_id': self.edition_id, 'source': self.source,
                'faces': self.layout.as_dict()}


def init_editions(db):
    db.execute('''CREATE TABLE IF NOT EXISTS editions (
        edition_id TEXT PRIMARY KEY, source TEXT NOT NULL, faces TEXT NOT NULL
    )''')


def get_edition(db, edition_id):
    row = db.execute('SELECT source, faces FROM editions WHERE edition_id = ?',
                     (edition_id,)).fetchone()
    if row is None:
        raise KeyError('unknown_edition')
    return Edition(edition_id, row[0], parse_layout(json.loads(row[1])))


def save_edition(db, edition):
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('INSERT INTO editions VALUES (?, ?, ?) ON CONFLICT(edition_id) DO NOTHING',
                   (edition.edition_id, edition.source, pack(edition.layout.as_dict())))
        original = get_edition(db, edition.edition_id)
        if original != edition:
            raise Conflict('edition_id_conflict')
        return original

from dataclasses import asdict, dataclass

from press.coordinates import normalize_turn
from proof.layout import require_face
from wire import identifier


@dataclass(frozen=True)
class Loading:
    loading_id: int
    paper_id: str
    face: str
    turn: int

    def as_dict(self):
        return asdict(self)


def init_loadings(db):
    db.execute('''CREATE TABLE IF NOT EXISTS loadings (
        loading_id INTEGER PRIMARY KEY, paper_id TEXT NOT NULL,
        face TEXT NOT NULL CHECK (face IN ('front', 'back')),
        turn INTEGER NOT NULL CHECK (turn IN (0, 90, 180, 270))
    )''')


def load_paper(db, paper_id, face, turn):
    paper_id = identifier(paper_id, 'paper_id')
    face, turn = require_face(face), normalize_turn(turn)
    with db:
        db.execute('BEGIN IMMEDIATE')
        cursor = db.execute('INSERT INTO loadings(paper_id, face, turn) VALUES (?, ?, ?)',
                            (paper_id, face, turn))
        return Loading(cursor.lastrowid, paper_id, face, turn)


def get_active_loading(db):
    row = db.execute('''SELECT loading_id, paper_id, face, turn FROM loadings
        ORDER BY loading_id DESC LIMIT 1''').fetchone()
    return Loading(*row) if row is not None else None


def get_loading(db, loading_id):
    row = db.execute('SELECT loading_id, paper_id, face, turn FROM loadings WHERE loading_id = ?',
                     (loading_id,)).fetchone()
    if row is None:
        raise KeyError('unknown_loading')
    return Loading(*row)

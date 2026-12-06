from dataclasses import dataclass

from press.coordinates import paper_to_table
from press.loading import get_active_loading
from press.receipts import (lookup_attempt, read_request_evidence, read_touchup_evidence,
                            receipt_for_impression, save_attempt_outcome)
from proof.coverage import effective_face_cells
from proof.layout import Cell, FaceLayout, dimensions, ordered_cells, parse_cell, require_face
from wire import Conflict, identifier, pack, positive_id


@dataclass(frozen=True)
class ImpressionCommand:
    attempt_id: int
    request_id: str
    kind: str
    order_id: str
    paper_id: str
    face: str
    width: int
    height: int
    paper_cells: tuple[Cell, ...]
    touchup_id: str | None

    @classmethod
    def parse(cls, body):
        kind = body.get('kind')
        if kind not in ('ordinary', 'touchup'):
            raise ValueError('invalid_impression_kind')
        touchup_id = body.get('touchup_id')
        cells = body.get('paper_cells')
        if not isinstance(cells, list):
            raise ValueError('invalid_paper_cells')
        if kind == 'touchup':
            touchup_id = identifier(touchup_id, 'touchup_id')
            if len(cells) != 1:
                raise ValueError('single_touchup_cell_required')
        elif touchup_id is not None:
            raise ValueError('unexpected_touchup_id')
        width, height = dimensions(body.get('width'), body.get('height'))
        layout = FaceLayout(width, height, tuple(map(parse_cell, cells)))
        return cls(positive_id(body.get('attempt_id'), 'attempt_id'),
                   identifier(body.get('request_id'), 'request_id'), kind,
                   identifier(body.get('order_id'), 'order_id'),
                   identifier(body.get('paper_id'), 'paper_id'), require_face(body.get('face')),
                   width, height, effective_face_cells(layout), touchup_id)

    def obligation_key(self):
        return pack([self.kind, self.order_id, self.paper_id, self.face, self.width, self.height,
                     self.paper_cells, self.touchup_id])


def init_impressions(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS impressions (
        impression_id INTEGER PRIMARY KEY,
        loading_id INTEGER NOT NULL REFERENCES loadings(loading_id),
        attempt_id INTEGER NOT NULL UNIQUE, request_id TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('ordinary', 'touchup')),
        order_id TEXT NOT NULL, touchup_id TEXT,
        width TEXT NOT NULL, height TEXT NOT NULL, table_cells TEXT NOT NULL,
        obligation TEXT NOT NULL,
        CHECK ((kind = 'touchup') = (touchup_id IS NOT NULL))
    );
    CREATE UNIQUE INDEX IF NOT EXISTS first_touchup ON impressions(touchup_id)
        WHERE touchup_id IS NOT NULL;
    CREATE UNIQUE INDEX IF NOT EXISTS first_ordinary ON impressions(request_id)
        WHERE touchup_id IS NULL;
    CREATE INDEX IF NOT EXISTS impressions_by_order ON impressions(order_id, impression_id);''')


def _refusal(loading, command):
    if loading is None:
        return 'no_paper'
    if loading.paper_id != command.paper_id:
        return 'wrong_paper'
    if loading.face != command.face:
        return 'wrong_face'
    return None


def _existing_receipt(db, command, obligation):
    if command.kind == 'touchup':
        original = read_touchup_evidence(db, command.touchup_id)
    else:
        original = read_request_evidence(db, command.request_id)
    if original is None:
        return None
    stored, = db.execute('SELECT obligation FROM impressions WHERE impression_id = ?',
                         (original.impression_id,)).fetchone()
    if stored != obligation:
        raise Conflict('press_obligation_conflict')
    return original


def _strike(db, command, loading, obligation):
    table_cells = ordered_cells(paper_to_table(cell, command.width, command.height, loading.turn)
                                for cell in command.paper_cells)
    cursor = db.execute('''INSERT INTO impressions
        (loading_id, attempt_id, request_id, kind, order_id, touchup_id, width, height, table_cells, obligation)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
        (loading.loading_id, command.attempt_id, command.request_id, command.kind,
         command.order_id, command.touchup_id, str(command.width), str(command.height),
         pack(table_cells), obligation))
    return receipt_for_impression(db, cursor.lastrowid)


def execute_impression(db, command):
    obligation = command.obligation_key()
    attempt_key = pack([command.request_id, obligation])
    with db:
        db.execute('BEGIN IMMEDIATE')
        prior = lookup_attempt(db, command.attempt_id)
        if prior is not None:
            if prior.fingerprint != attempt_key:
                raise Conflict('attempt_id_conflict')
            return prior.outcome
        receipt = _existing_receipt(db, command, obligation)
        if receipt is None:
            # A pilot paper whose final delivery cutover is established rejects
            # new strikes, including in-flight first impressions that have not
            # landed yet.  Re-claims of existing requests/touchups were served
            # above and remain available.
            finalized = db.execute(
                'SELECT 1 FROM delivery_cutoffs WHERE paper_id = ? LIMIT 1',
                (command.paper_id,)).fetchone()
            if finalized is not None:
                raise Conflict('paper_finalized')
            loading = get_active_loading(db)
            reason = _refusal(loading, command)
            if reason is not None:
                outcome = {'state': 'rejected', 'reason': reason}
                save_attempt_outcome(db, command.attempt_id, attempt_key, outcome)
                return outcome
            receipt = _strike(db, command, loading, obligation)
        outcome = {'state': 'settled', 'receipt': receipt.as_dict()}
        save_attempt_outcome(db, command.attempt_id, attempt_key, outcome)
        return outcome

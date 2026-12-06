from dataclasses import dataclass

from wire import Conflict, pack


@dataclass(frozen=True)
class OrderAttempt:
    attempt_id: int
    request_id: str
    touchup_id: str | None
    observation: str


def init_order_attempts(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS execution_requests (
        request_id TEXT PRIMARY KEY, parameters TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS order_attempts (
        attempt_id INTEGER PRIMARY KEY, request_id TEXT NOT NULL REFERENCES execution_requests(request_id),
        touchup_id TEXT REFERENCES touchup_orders(touchup_id),
        observation TEXT NOT NULL CHECK (observation IN ('sent', 'unknown', 'rejected', 'received'))
    );
    CREATE INDEX IF NOT EXISTS order_attempts_touchup ON order_attempts(touchup_id, attempt_id);''')


def register_attempt(db, request_id, parameters, touchup_id):
    encoded = pack(parameters)
    with db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('INSERT INTO execution_requests VALUES (?, ?) ON CONFLICT(request_id) DO NOTHING',
                   (request_id, encoded))
        stored, = db.execute('SELECT parameters FROM execution_requests WHERE request_id = ?',
                             (request_id,)).fetchone()
        if stored != encoded:
            raise Conflict('request_id_conflict')
        cursor = db.execute('INSERT INTO order_attempts(request_id, touchup_id, observation) VALUES (?, ?, ?)',
                            (request_id, touchup_id, 'sent'))
        return OrderAttempt(cursor.lastrowid, request_id, touchup_id, 'sent')


def record_attempt_observation(db, attempt_id, observation):
    with db:
        # A late transport observation cannot replace a definitive press outcome.
        db.execute('''UPDATE order_attempts SET observation = ?
            WHERE attempt_id = ? AND observation IN ('sent', 'unknown')''',
                   (observation, attempt_id))


def list_attempts(db, touchup_id):
    rows = db.execute('''SELECT attempt_id, request_id, touchup_id, observation FROM order_attempts
        WHERE touchup_id = ? ORDER BY attempt_id''', (touchup_id,))
    return tuple(OrderAttempt(*row) for row in rows)

import json

from orders.attempts import list_attempts, record_attempt_observation, register_attempt
from orders.issue import get_sheet_order
from orders.requirements import requirements_for_face
from orders.touchup import get_touchup
from press.coordinates import table_to_paper
from proof.layout import parse_cell, require_face
from wire import Unavailable, identifier, pack, positive_id


def init_settlements(db):
    db.execute('''CREATE TABLE IF NOT EXISTS settlements (
        touchup_id TEXT PRIMARY KEY REFERENCES touchup_orders(touchup_id), receipt TEXT NOT NULL
    )''')


def _saved_receipt(db, touchup_id):
    row = db.execute('SELECT receipt FROM settlements WHERE touchup_id = ?', (touchup_id,)).fetchone()
    return json.loads(row[0]) if row is not None else None


def _touchup_state(touchup, state, receipt=None):
    result = {'touchup_id': touchup.touchup_id, 'state': state}
    if receipt is not None:
        result['receipt'] = receipt
    return result


def accept_touchup_receipt(db, touchup, receipt):
    sheet = get_sheet_order(db, touchup.order_id)
    layout = requirements_for_face(sheet.requirements, touchup.face)
    try:
        expected = (touchup.touchup_id, touchup.order_id, touchup.paper_id, touchup.face)
        actual = tuple(receipt[key] for key in ('touchup_id', 'order_id', 'paper_id', 'face'))
        if (receipt['kind'] != 'touchup' or actual != expected
                or (receipt['width'], receipt['height']) != (layout.width, layout.height)):
            raise ValueError('receipt_target_mismatch')
        positive_id(receipt['loading_id'], 'loading_id')
        positive_id(receipt['impression_id'], 'impression_id')
        cells = [table_to_paper(parse_cell(point), layout.width, layout.height, receipt['turn'])
                 for point in receipt['table_cells']]
        if cells != [touchup.cell]:
            raise ValueError('receipt_cell_mismatch')
    except (KeyError, TypeError, ValueError) as exc:
        raise Unavailable('unverified_touchup_evidence') from exc
    first = dict(receipt, paper_cell=list(touchup.cell))
    with db:
        db.execute('INSERT INTO settlements VALUES (?, ?) ON CONFLICT(touchup_id) DO NOTHING',
                   (touchup.touchup_id, pack(first)))
        return _saved_receipt(db, touchup.touchup_id)


def execute_order(db, press, body):
    request_id = identifier(body.get('request_id'), 'request_id')
    touchup = None
    if 'touchup_id' in body:
        if set(body) != {'request_id', 'touchup_id'}:
            raise ValueError('invalid_touchup_execution_parameters')
        touchup_id = identifier(body.get('touchup_id'), 'touchup_id')
        parameters = {'touchup_id': touchup_id}
        touchup = get_touchup(db, touchup_id)
        sheet, face = get_sheet_order(db, touchup.order_id), touchup.face
    else:
        if set(body) != {'request_id', 'order_id', 'face'}:
            raise ValueError('invalid_sheet_execution_parameters')
        order_id = identifier(body.get('order_id'), 'order_id')
        face = require_face(body.get('face'))
        parameters = {'order_id': order_id, 'face': face}
        sheet = get_sheet_order(db, order_id)
        touchup_id = None
    layout = requirements_for_face(sheet.requirements, face)
    target = [touchup.cell] if touchup else layout.cells
    attempt = register_attempt(db, request_id, parameters, touchup_id)
    if touchup:
        original = _saved_receipt(db, touchup_id)
        if original is not None:
            record_attempt_observation(db, attempt.attempt_id, 'received')
            return _touchup_state(touchup, 'settled', original)
    command = {
        'attempt_id': attempt.attempt_id, 'request_id': request_id,
        'kind': 'touchup' if touchup else 'ordinary', 'order_id': sheet.order_id,
        'paper_id': sheet.paper_id, 'face': face, 'touchup_id': touchup_id,
        'width': layout.width, 'height': layout.height, 'paper_cells': target,
    }
    try:
        result = press.submit_impression(command)
        if result['state'] == 'rejected':
            record_attempt_observation(db, attempt.attempt_id, 'rejected')
            return result
        if result['state'] != 'settled':
            raise Unavailable('unknown_press_outcome')
        if touchup:
            first = accept_touchup_receipt(db, touchup, result['receipt'])
            result = _touchup_state(touchup, 'settled', first)
        record_attempt_observation(db, attempt.attempt_id, 'received')
        return result
    except Unavailable:
        record_attempt_observation(db, attempt.attempt_id, 'unknown')
        if touchup:
            return _touchup_state(touchup, 'pending')
        return {'request_id': request_id, 'state': 'pending'}


def get_touchup_status(db, press, touchup_id):
    touchup = get_touchup(db, touchup_id)
    original = _saved_receipt(db, touchup_id)
    if original is not None:
        return _touchup_state(touchup, 'settled', original)
    attempts = list_attempts(db, touchup_id)
    if not attempts:
        return _touchup_state(touchup, 'unstarted')
    try:
        receipt = press.query_touchup_evidence(touchup_id)
        if receipt is not None:
            return _touchup_state(touchup, 'settled', accept_touchup_receipt(db, touchup, receipt))
        unresolved = False
        for attempt in attempts:
            if attempt.observation == 'rejected':
                continue
            outcome = press.query_attempt(attempt.attempt_id)
            if outcome is None:
                unresolved = True
            elif outcome['state'] == 'settled':
                first = accept_touchup_receipt(db, touchup, outcome['receipt'])
                return _touchup_state(touchup, 'settled', first)
            elif outcome['state'] == 'rejected':
                record_attempt_observation(db, attempt.attempt_id, 'rejected')
            else:
                unresolved = True
        return _touchup_state(touchup, 'pending' if unresolved else 'unstarted')
    except Unavailable:
        return _touchup_state(touchup, 'pending')

from dataclasses import dataclass

from delivery.lookup import find_delivery
from delivery.manifest import build_manifest, encode_manifest
from inspection.recheck import build_inspection, inspect_sheet
from orders.issue import get_sheet_order
from wire import Conflict, Unavailable


@dataclass(frozen=True)
class DeliveryPending:
    delivery_id: str
    order_id: str


def init_deliveries(db):
    db.execute('''CREATE TABLE IF NOT EXISTS deliveries (
        delivery_id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES sheet_orders(order_id),
        inspection_id INTEGER NOT NULL REFERENCES inspections(inspection_id), manifest TEXT NOT NULL
    )''')


def _same_order(existing, order_id):
    if existing.order_id != order_id:
        raise Conflict('delivery_id_conflict')
    return existing


def _insert_manifest(db, delivery_id, order_id, inspection):
    proposed = build_manifest(delivery_id, inspection)
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = find_delivery(db, delivery_id)
        if existing is not None:
            return _same_order(existing, order_id)
        db.execute('INSERT INTO deliveries VALUES (?, ?, ?, ?)',
                   (delivery_id, order_id, inspection.inspection_id, encode_manifest(proposed)))
        return proposed


def _one_delivery_per_pilot_order(db, order_id, delivery_id):
    row = db.execute('''SELECT delivery_id FROM deliveries
                        WHERE order_id = ? AND delivery_id <> ? LIMIT 1''',
                     (order_id, delivery_id)).fetchone()
    if row is not None:
        raise Conflict('delivery_order_conflict')


def seal_delivery(db, press, delivery_id, order_id):
    existing = find_delivery(db, delivery_id)
    if existing is not None:
        return _same_order(existing, order_id)

    sheet = get_sheet_order(db, order_id)
    if sheet.final_delivery:
        _one_delivery_per_pilot_order(db, order_id, delivery_id)

    # Ordinary verification read.  A failure here keeps the original 503
    # behaviour for evidence that cannot be read.
    inspection = inspect_sheet(db, press, sheet)
    if not inspection.accepted:
        raise Conflict('incomplete_sheet')

    if not sheet.final_delivery:
        # Ordinary sheets and old deliveries follow the original path exactly:
        # no press-side cutover lock is established.
        return _insert_manifest(db, delivery_id, order_id, inspection)

    # Pilot final delivery: the press cutover is the authoritative 终印
    # confirmation.  It re-adjudicates both frozen faces with effective
    # coverage and establishes the paper's finalization lock.
    try:
        bundle = press.cutover_delivery(delivery_id, order_id)
    except Unavailable:
        # The press may already have committed the cutover even though the
        # reply was lost.  No deliverable exists under this number yet; the
        # same number and parameters may continue after the ends reconnect.
        return DeliveryPending(delivery_id, order_id)

    final_inspection = build_inspection(db, sheet, bundle)
    if not final_inspection.accepted:
        raise Conflict('incomplete_sheet')
    _one_delivery_per_pilot_order(db, order_id, delivery_id)
    return _insert_manifest(db, delivery_id, order_id, final_inspection)

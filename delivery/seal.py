from delivery.eligibility import require_delivery_eligibility
from delivery.lookup import find_delivery
from delivery.manifest import build_manifest, encode_manifest
from wire import Conflict


def init_deliveries(db):
    db.execute('''CREATE TABLE IF NOT EXISTS deliveries (
        delivery_id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES sheet_orders(order_id),
        inspection_id INTEGER NOT NULL REFERENCES inspections(inspection_id), manifest TEXT NOT NULL
    )''')


def _same_order(existing, order_id):
    if existing.order_id != order_id:
        raise Conflict('delivery_id_conflict')
    return existing


def seal_delivery(db, press, delivery_id, order_id):
    existing = find_delivery(db, delivery_id)
    if existing is not None:
        return _same_order(existing, order_id)
    try:
        inspection = require_delivery_eligibility(db, press, order_id)
    except Conflict:
        existing = find_delivery(db, delivery_id)
        if existing is not None:
            return _same_order(existing, order_id)
        raise
    proposed = build_manifest(delivery_id, inspection)
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = find_delivery(db, delivery_id)
        if existing is not None:
            return _same_order(existing, order_id)
        db.execute('INSERT INTO deliveries VALUES (?, ?, ?, ?)',
                   (delivery_id, order_id, inspection.inspection_id, encode_manifest(proposed)))
        return proposed

from delivery.manifest import decode_manifest


def find_delivery(db, delivery_id):
    row = db.execute('SELECT manifest FROM deliveries WHERE delivery_id = ?', (delivery_id,)).fetchone()
    return decode_manifest(row[0]) if row is not None else None


def get_delivery(db, delivery_id):
    manifest = find_delivery(db, delivery_id)
    if manifest is None:
        raise KeyError('unknown_delivery')
    return manifest

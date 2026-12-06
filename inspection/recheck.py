from dataclasses import dataclass

from inspection.compare import FaceComparison, compare_faces
from inspection.defects import MissingCell, list_defects
from inspection.faces import collect_face_coverage, effective_coverage
from orders.issue import SheetOrder
from wire import Unavailable, pack


@dataclass(frozen=True)
class InspectionResult:
    inspection_id: int
    sheet: SheetOrder
    faces: dict[str, FaceComparison]
    defects: tuple[MissingCell, ...]
    receipts: tuple[dict, ...]
    damage: dict | None = None
    pilot: bool = False

    @property
    def accepted(self):
        return not self.defects

    def as_dict(self):
        result = {'inspection_id': self.inspection_id, 'order_id': self.sheet.order_id,
                  'paper_id': self.sheet.paper_id, 'edition_id': self.sheet.requirements.edition_id,
                  'accepted': self.accepted,
                  'faces': {name: face.as_dict() for name, face in self.faces.items()},
                  'defects': [defect.as_dict() for defect in self.defects],
                  'receipts': list(self.receipts)}
        # Pilot snapshots carry the sealed damage original (null when the paper
        # was never damaged); ordinary sheets keep the original shape.
        if self.pilot:
            result['damage'] = self.damage
        return result


def init_inspections(db):
    db.execute('''CREATE TABLE IF NOT EXISTS inspections (
        inspection_id INTEGER PRIMARY KEY, order_id TEXT NOT NULL REFERENCES sheet_orders(order_id),
        snapshot TEXT NOT NULL
    )''')


def damage_public(damage):
    return {key: damage[key] for key in
            ('damage_id', 'order_id', 'paper_id', 'face', 'cell')}


def build_inspection(db, sheet, bundle):
    evidence = bundle.get('receipts') if isinstance(bundle, dict) else None
    damages = bundle.get('damages') if isinstance(bundle, dict) else None
    if not isinstance(evidence, list):
        raise Unavailable('invalid_sheet_evidence')
    try:
        receipts = tuple(sorted(evidence, key=lambda receipt: receipt['impression_id']))
        coverage = collect_face_coverage(sheet.order_id, sheet.paper_id, receipts)
        coverage = effective_coverage(coverage, damages or ())
    except (KeyError, TypeError, ValueError) as exc:
        raise Unavailable('invalid_sheet_evidence') from exc
    comparisons = compare_faces(sheet.requirements, coverage)
    defects = list_defects(sheet.paper_id, comparisons)
    damage_payload = None
    if sheet.final_delivery and damages:
        ordered = sorted(damages, key=lambda item: item.get('seq', 0))
        damage_payload = damage_public(ordered[0])
    with db:
        cursor = db.execute('INSERT INTO inspections(order_id, snapshot) VALUES (?, ?)',
                            (sheet.order_id, '{}'))
        result = InspectionResult(cursor.lastrowid, sheet, comparisons, defects, receipts,
                                  damage=damage_payload, pilot=sheet.final_delivery)
        db.execute('UPDATE inspections SET snapshot = ? WHERE inspection_id = ?',
                   (pack(result.as_dict()), result.inspection_id))
        return result


def inspect_sheet(db, press, sheet):
    bundle = press.query_sheet_bundle(sheet.order_id, sheet.paper_id)
    return build_inspection(db, sheet, bundle)

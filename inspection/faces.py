from dataclasses import dataclass

from press.coordinates import table_to_paper
from proof.layout import Cell, FACES, ordered_cells, parse_cell, require_face


@dataclass(frozen=True)
class FaceCoverage:
    cells: tuple[Cell, ...]
    origins: dict[Cell, tuple[int, ...]]


def collect_face_coverage(order_id, paper_id, receipts):
    by_face = {face: {} for face in FACES}
    for receipt in receipts:
        if (receipt['order_id'], receipt['paper_id']) != (order_id, paper_id):
            continue
        face = require_face(receipt['face'])
        for point in receipt['table_cells']:
            cell = table_to_paper(parse_cell(point), receipt['width'], receipt['height'], receipt['turn'])
            by_face[face].setdefault(cell, set()).add(receipt['impression_id'])
    return {
        face: FaceCoverage(ordered_cells(origins), {cell: tuple(sorted(ids)) for cell, ids in origins.items()})
        for face, origins in by_face.items()
    }


def effective_coverage(coverage, damages):
    """Drop origins invalidated by registered single-cell damage.

    A damage record carries ``cell`` and ``base_impression_id`` (the highest
    impression id committed before the damage).  For the damaged cell only,
    origins at or below the boundary are removed; impressions struck after the
    damage (id above the boundary) remain (or restore) coverage.  Other cells
    are untouched.
    """
    effective = {}
    for face in FACES:
        origins = {cell: list(ids) for cell, ids in coverage[face].origins.items()}
        for damage in damages or ():
            if damage.get('face') != face:
                continue
            cell = parse_cell(damage.get('cell'))
            boundary = int(damage.get('base_impression_id', 0) or 0)
            ids = origins.get(cell)
            if ids is None:
                continue
            kept = tuple(impression_id for impression_id in ids
                         if impression_id > boundary)
            if kept:
                origins[cell] = kept
            else:
                origins.pop(cell, None)
        cells = ordered_cells(origins.keys())
        effective[face] = FaceCoverage(
            cells, {cell: tuple(sorted(origins[cell])) for cell in cells})
    return effective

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

from dataclasses import asdict, dataclass

from proof.layout import Cell, FACES
from wire import Conflict


@dataclass(frozen=True)
class MissingCell:
    paper_id: str
    face: str
    cell: Cell

    def as_dict(self):
        return {**asdict(self), 'cell': list(self.cell)}


def list_defects(paper_id, comparisons):
    return tuple(MissingCell(paper_id, face, cell)
                 for face in FACES for cell in comparisons[face].missing)


def require_open_defect(defects, paper_id, face, cell):
    for defect in defects:
        if (defect.paper_id, defect.face, defect.cell) == (paper_id, face, cell):
            return defect
    raise Conflict('no_open_defect')

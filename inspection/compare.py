from dataclasses import dataclass

from inspection.faces import FaceCoverage
from orders.requirements import requirements_for_face
from proof.layout import Cell, FACES, ordered_cells


@dataclass(frozen=True)
class FaceComparison:
    targets: tuple[Cell, ...]
    coverage: FaceCoverage
    missing: tuple[Cell, ...]

    def as_dict(self):
        return {'targets': [list(cell) for cell in self.targets],
                'covered': [list(cell) for cell in self.coverage.cells],
                'missing': [list(cell) for cell in self.missing],
                'origins': [{'cell': list(cell), 'impression_ids': list(self.coverage.origins[cell])}
                            for cell in self.coverage.cells]}


def compare_faces(requirements, coverage):
    comparisons = {}
    for face in FACES:
        targets = requirements_for_face(requirements, face).cells
        face_coverage = coverage[face]
        missing = ordered_cells(set(targets).difference(face_coverage.cells))
        comparisons[face] = FaceComparison(targets, face_coverage, missing)
    return comparisons

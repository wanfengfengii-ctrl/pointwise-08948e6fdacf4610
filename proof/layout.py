from dataclasses import dataclass

FACES = ('front', 'back')
Cell = tuple[int, int]


def require_face(value):
    if value not in FACES:
        raise ValueError('invalid_face')
    return value


def parse_cell(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError('invalid_cell')
    x, y = value
    if type(x) is not int or type(y) is not int:
        raise ValueError('invalid_cell')
    return x, y


def dimensions(width, height):
    if type(width) is not int or type(height) is not int or min(width, height) < 1:
        raise ValueError('invalid_dimensions')
    return width, height


def ordered_cells(cells):
    return tuple(sorted(set(cells), key=lambda cell: (cell[1], cell[0])))


@dataclass(frozen=True)
class FaceLayout:
    width: int
    height: int
    cells: tuple[Cell, ...]

    def as_dict(self):
        return {'width': self.width, 'height': self.height,
                'cells': [list(cell) for cell in self.cells]}


@dataclass(frozen=True)
class SheetLayout:
    front: FaceLayout
    back: FaceLayout

    def as_dict(self):
        return {face: getattr(self, face).as_dict() for face in FACES}


def parse_layout(value):
    if not isinstance(value, dict) or set(value) != set(FACES):
        raise ValueError('two_faces_required')
    faces = {}
    for face in FACES:
        spec = value[face]
        if not isinstance(spec, dict) or not isinstance(spec.get('cells'), list):
            raise ValueError('invalid_face_layout')
        width, height = dimensions(spec.get('width'), spec.get('height'))
        faces[face] = FaceLayout(width, height, tuple(map(parse_cell, spec['cells'])))
    return SheetLayout(**faces)

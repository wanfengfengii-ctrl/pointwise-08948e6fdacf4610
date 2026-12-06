from proof.layout import FaceLayout, ordered_cells


def effective_face_cells(layout: FaceLayout):
    for x, y in layout.cells:
        if not (0 <= x < layout.width and 0 <= y < layout.height):
            raise ValueError('outside_layout')
    return ordered_cells(layout.cells)

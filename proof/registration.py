from dataclasses import replace

from proof.coverage import effective_face_cells
from proof.layout import SheetLayout, parse_layout
from proof.revisions import Edition, save_edition
from wire import identifier


def register_proof(db, body):
    edition_id = identifier(body.get('edition_id'), 'edition_id')
    source = identifier(body.get('source'), 'source')
    layout = parse_layout(body.get('faces'))
    effective = SheetLayout(
        replace(layout.front, cells=effective_face_cells(layout.front)),
        replace(layout.back, cells=effective_face_cells(layout.back)),
    )
    return save_edition(db, Edition(edition_id, source, effective))

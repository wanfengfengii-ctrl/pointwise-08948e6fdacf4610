from dataclasses import dataclass

from proof.layout import SheetLayout, require_face
from proof.revisions import Edition


@dataclass(frozen=True)
class FrozenRequirements:
    edition_id: str
    source: str
    layout: SheetLayout


def freeze_requirements(edition: Edition):
    return FrozenRequirements(edition.edition_id, edition.source, edition.layout)


def requirements_for_face(requirements, face):
    return getattr(requirements.layout, require_face(face))

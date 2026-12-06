import json
from dataclasses import asdict, dataclass

from inspection.recheck import InspectionResult
from wire import pack


@dataclass(frozen=True)
class DeliveryManifest:
    delivery_id: str
    order_id: str
    paper_id: str
    edition_id: str
    source: str
    inspection: dict

    def as_dict(self):
        return asdict(self)


def build_manifest(delivery_id, inspection: InspectionResult):
    sheet = inspection.sheet
    return DeliveryManifest(delivery_id, sheet.order_id, sheet.paper_id,
                            sheet.requirements.edition_id, sheet.requirements.source,
                            inspection.as_dict())


def encode_manifest(manifest):
    return pack(manifest.as_dict())


def decode_manifest(encoded):
    return DeliveryManifest(**json.loads(encoded))

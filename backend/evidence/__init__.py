"""Evidence normalization and fusion components."""

from .fusion import assess_requirements, decide_status
from .normalizer import (
    EvidenceRecord,
    EvidenceRelationship,
    EvidenceSource,
    normalize_evidence,
)

__all__ = [
    "EvidenceRecord",
    "EvidenceRelationship",
    "EvidenceSource",
    "assess_requirements",
    "decide_status",
    "normalize_evidence",
]

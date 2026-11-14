"""Evidence-based faculty-inventor resolution interfaces."""

from .matching import FacultyPatentMatch, FacultyPatentMatcher
from .models import FacultyPatentResolution, ResolutionEvidence
from .resolver import FacultyPatentResolver

__all__ = [
    "FacultyPatentMatch",
    "FacultyPatentMatcher",
    "FacultyPatentResolution",
    "FacultyPatentResolver",
    "ResolutionEvidence",
]

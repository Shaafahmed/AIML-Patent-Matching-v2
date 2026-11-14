"""Patent discovery interfaces."""

from .candidate_generation import (
	FacultyPatentCandidate,
	FacultyPatentCandidateGenerator,
)
from .discoverer import PatentDiscoverer
from .journal_source import IPIndiaJournalSource
from .models import PatentRecord

__all__ = [
	"FacultyPatentCandidate",
	"FacultyPatentCandidateGenerator",
	"IPIndiaJournalSource",
	"PatentDiscoverer",
	"PatentRecord",
]

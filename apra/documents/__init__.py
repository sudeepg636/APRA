"""Stage I1 document types: research paper (IEEE), executive summary, systematic review (PRISMA), research
proposal, comparative analysis, annotated bibliography. See types.py for the registry."""
from apra.documents.types import TYPES, DocumentType, all_types, detect, get, topic_of

__all__ = ["TYPES", "DocumentType", "all_types", "detect", "get", "topic_of"]

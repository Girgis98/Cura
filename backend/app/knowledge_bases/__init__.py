"""Knowledge-base spaces, memberships, and review-gated user submissions."""

from app.knowledge_bases.service import (
    KnowledgeBaseAccessError,
    KnowledgeBaseRequestTransitionError,
    accessible_spaces,
    ensure_space_access,
    finalize_request_processing,
)

__all__ = [
    "KnowledgeBaseAccessError",
    "KnowledgeBaseRequestTransitionError",
    "accessible_spaces",
    "ensure_space_access",
    "finalize_request_processing",
]

from fastapi import APIRouter

from app.api.v1 import (
    audit,
    auth,
    conversations,
    documents,
    health,
    knowledge_bases,
    playground,
    providers,
    retrieval,
    roles,
    users,
)
from app.core.config import get_settings

api_router = APIRouter(prefix=get_settings().api_v1_prefix)
api_router.include_router(auth.router)
api_router.include_router(roles.router)
api_router.include_router(users.router)
api_router.include_router(audit.router)
api_router.include_router(conversations.router)
api_router.include_router(playground.router)
api_router.include_router(knowledge_bases.router)
api_router.include_router(documents.router)
api_router.include_router(retrieval.router)
api_router.include_router(providers.router)

root_router = APIRouter()
root_router.include_router(health.router)

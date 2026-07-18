from __future__ import annotations

from typing import Annotated

import structlog
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_user
from app.core.config import get_settings
from app.core.logging import hash_identifier
from app.core.security import create_access_token
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import LoginRequest, LoginResponse, UserPublic
from app.services.auth import authenticate_user

router = APIRouter(prefix="/auth", tags=["authentication"])
logger = structlog.get_logger()


@router.post("/login", response_model=LoginResponse)
def login(
    credentials: LoginRequest,
    session: Annotated[Session, Depends(get_db)],
) -> LoginResponse:
    user = authenticate_user(session, email=str(credentials.email), password=credentials.password)
    if user is None:
        logger.warning("auth.login_failed")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    settings = get_settings()
    access_token = create_access_token(user_id=user.id, settings=settings)
    logger.info(
        "auth.login_succeeded",
        actor_id_hash=hash_identifier(user.id),
        role=user.role.value,
    )
    return LoginResponse(
        access_token=access_token,
        expires_in=settings.access_token_expire_minutes * 60,
        user=UserPublic.model_validate(user),
    )


@router.get("/me", response_model=UserPublic)
def read_current_user(
    current_user: Annotated[User, Depends(get_current_user)],
) -> UserPublic:
    return UserPublic.model_validate(current_user)

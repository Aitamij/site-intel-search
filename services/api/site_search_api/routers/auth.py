"""Контроллер аутентификации и профиля пользователя панели управления (ФТ-18, НТ-02)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from site_search_common.models import AdminUser
from site_search_common.schemas import UserRole

from ..api_schemas import (
    AdminProfileResponse,
    ChangePasswordRequest,
    LoginRequest,
    TokenResponse,
)
from ..repositories import AdminUserRepository
from ..security import JwtTokenService, PasswordHasher, get_current_admin, get_db_session

router = APIRouter(prefix="/api/v1/admin/auth", tags=["admin-auth"])


@router.post("/login", response_model=TokenResponse)
def admin_login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db_session),
) -> TokenResponse:
    """Авторизует администратора или пользователя сайтов и выдаёт JWT Bearer-токен."""
    user = AdminUserRepository.get_by_username(db, payload.username.strip())
    if user is None or not user.is_active or not PasswordHasher.verify_password(
        payload.password, user.password_hash
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверное имя пользователя или пароль.",
        )

    jwt_service: JwtTokenService = request.app.state.jwt_service
    token = jwt_service.create_access_token(
        user_id=user.id, username=user.username, role=user.role
    )
    return TokenResponse(
        access_token=token,
        expires_in_minutes=jwt_service.expire_minutes,
        username=user.username,
        full_name=user.full_name,
        role=UserRole(user.role),
    )


@router.get("/me", response_model=AdminProfileResponse)
def get_admin_profile(
    user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db_session),
) -> AdminProfileResponse:
    """Возвращает профиль текущего пользователя, его роль и список доступных сайтов."""
    allowed_ids = AdminUserRepository.get_allowed_site_ids(db, user)
    return AdminProfileResponse(
        id=user.id,
        username=user.username,
        full_name=user.full_name,
        role=UserRole(user.role),
        is_active=user.is_active,
        allowed_site_ids=allowed_ids,
    )


@router.post("/change-password", status_code=status.HTTP_204_NO_CONTENT)
def change_own_password(
    payload: ChangePasswordRequest,
    user: AdminUser = Depends(get_current_admin),
    db: Session = Depends(get_db_session),
) -> Response:
    """Позволяет текущему пользователю сменить собственный пароль."""
    if not PasswordHasher.verify_password(payload.current_password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Текущий пароль указан неверно.",
        )
    AdminUserRepository.update_password(db, user, payload.new_password)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

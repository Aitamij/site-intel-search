"""Контроллер аутентификации администраторов (ФТ-18, НТ-02)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from site_search_common.models import AdminUser

from ..api_schemas import AdminProfileResponse, LoginRequest, TokenResponse
from ..repositories import AdminUserRepository
from ..security import JwtTokenService, PasswordHasher, get_current_admin, get_db_session

router = APIRouter(prefix="/api/v1/admin/auth", tags=["admin-auth"])


@router.post("/login", response_model=TokenResponse)
def admin_login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db_session),
) -> TokenResponse:
    """Авторизует администратора по логину/паролю и выдаёт JWT Bearer-токен."""
    user = AdminUserRepository.get_by_username(db, payload.username.strip())
    if user is None or not user.is_active or not PasswordHasher.verify_password(
        payload.password, user.password_hash
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверное имя пользователя или пароль.",
        )

    jwt_service: JwtTokenService = request.app.state.jwt_service
    token = jwt_service.create_access_token(user_id=user.id, username=user.username)
    return TokenResponse(
        access_token=token,
        expires_in_minutes=jwt_service.expire_minutes,
        username=user.username,
        full_name=user.full_name,
    )


@router.get("/me", response_model=AdminProfileResponse)
def get_admin_profile(admin: AdminUser = Depends(get_current_admin)) -> AdminProfileResponse:
    """Возвращает профиль текущего авторизованного администратора."""
    return AdminProfileResponse.model_validate(admin)

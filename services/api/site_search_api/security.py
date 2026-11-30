"""Аутентификация администратора: хэширование паролей и JWT Bearer-токены (ФТ-18, НТ-02)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from site_search_common.models import AdminUser, UserSiteAccess
from site_search_common.schemas import UserRole

bearer_scheme = HTTPBearer(auto_error=False)


class PasswordHasher:
    """Хэширование паролей на базе PBKDF2-HMAC-SHA256 со случайной солью."""

    ITERATIONS = 260_000

    @classmethod
    def hash_password(cls, plain_password: str) -> str:
        salt = secrets.token_hex(16)
        dk = hashlib.pbkdf2_hmac(
            "sha256",
            plain_password.encode("utf-8"),
            salt.encode("utf-8"),
            cls.ITERATIONS,
        )
        return f"pbkdf2_sha256${cls.ITERATIONS}${salt}${dk.hex()}"

    @classmethod
    def verify_password(cls, plain_password: str, stored_hash: str) -> bool:
        try:
            algo, iter_str, salt, expected_hex = stored_hash.split("$", 3)
            if algo != "pbkdf2_sha256":
                return False
            iterations = int(iter_str)
            dk = hashlib.pbkdf2_hmac(
                "sha256",
                plain_password.encode("utf-8"),
                salt.encode("utf-8"),
                iterations,
            )
            return hmac.compare_digest(dk.hex(), expected_hex)
        except Exception:
            return False


class JwtTokenService:
    """Выпуск и валидация JWT-токенов доступа административной панели."""

    def __init__(self, secret_key: str, algorithm: str = "HS256", expire_minutes: int = 480) -> None:
        self.secret_key = secret_key
        self.algorithm = algorithm
        self.expire_minutes = expire_minutes

    def create_access_token(
        self, user_id: str, username: str, role: str = UserRole.ADMIN.value
    ) -> str:
        now = datetime.now(timezone.utc)
        payload: dict[str, Any] = {
            "sub": user_id,
            "username": username,
            "role": role,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=self.expire_minutes)).timestamp()),
        }
        return jwt.encode(payload, self.secret_key, algorithm=self.algorithm)

    def decode_token(self, token: str) -> dict[str, Any]:
        try:
            return jwt.decode(token, self.secret_key, algorithms=[self.algorithm])
        except jwt.ExpiredSignatureError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Срок действия токена авторизации истёк.",
            ) from exc
        except jwt.InvalidTokenError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Недействительный токен авторизации.",
            ) from exc


def get_db_session(request: Request):
    """FastAPI-зависимость для получения сессии БД."""
    session_factory = request.app.state.session_factory
    db: Session = session_factory()
    try:
        yield db
    finally:
        db.close()


def get_current_admin(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db_session),
) -> AdminUser:
    """Проверяет Bearer JWT и возвращает активную учётную запись администратора."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Требуется авторизация администратора.",
        )

    jwt_service: JwtTokenService = request.app.state.jwt_service
    payload = jwt_service.decode_token(credentials.credentials)
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Некорректная полезная нагрузка токена.",
        )

    user = db.execute(
        select(AdminUser)
        .where(AdminUser.id == user_id)
        .options(selectinload(AdminUser.site_accesses))
    ).scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Учётная запись пользователя не найдена или отключена.",
        )
    return user


def require_superuser(current_user: AdminUser = Depends(get_current_admin)) -> AdminUser:
    """Проверяет, что текущий пользователь обладает ролью администратора вышестоящей организации."""
    if current_user.role != UserRole.ADMIN.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Операция доступна только администратору системы.",
        )
    return current_user


def ensure_site_access(db: Session, user: AdminUser, site_id: str) -> None:
    """Проверяет право доступа пользователя панели к конкретному сайту (RBAC)."""
    if user.role == UserRole.ADMIN.value:
        return
    allowed = db.execute(
        select(UserSiteAccess.site_id).where(
            UserSiteAccess.user_id == user.id,
            UserSiteAccess.site_id == site_id,
        )
    ).scalar_one_or_none()
    if allowed is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="У вашей учётной записи нет доступа к выбранному сайту.",
        )

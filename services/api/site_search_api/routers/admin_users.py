"""Административный контроллер управления пользователями и правами доступа к сайтам (RBAC)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from site_search_common.models import AdminUser
from site_search_common.schemas import UserRole

from ..api_schemas import (
    AssignedSiteSummary,
    UserCreateRequest,
    UserResponse,
    UserUpdateRequest,
)
from ..repositories import AdminUserRepository
from ..security import get_db_session, require_superuser

router = APIRouter(prefix="/api/v1/admin/users", tags=["admin-users"])


def _serialize_user(user: AdminUser) -> UserResponse:
    assigned_sites = [
        AssignedSiteSummary(
            id=acc.site.id,
            name=acc.site.name,
            start_url=acc.site.start_url,
        )
        for acc in (user.site_accesses or [])
        if acc.site is not None
    ]
    assigned_sites.sort(key=lambda s: s.name.lower())
    return UserResponse(
        id=user.id,
        username=user.username,
        full_name=user.full_name,
        role=UserRole(user.role),
        is_active=user.is_active,
        created_at=user.created_at,
        site_ids=[s.id for s in assigned_sites],
        sites=assigned_sites,
    )


@router.get("", response_model=list[UserResponse])
def list_users(
    _admin: AdminUser = Depends(require_superuser),
    db: Session = Depends(get_db_session),
) -> list[UserResponse]:
    """Возвращает список всех пользователей панели и назначенных им сайтов."""
    return [_serialize_user(u) for u in AdminUserRepository.list_users(db)]


@router.post("", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreateRequest,
    _admin: AdminUser = Depends(require_superuser),
    db: Session = Depends(get_db_session),
) -> UserResponse:
    """Создаёт нового пользователя (оператора сайтов или администратора) с назначением доступных сайтов."""
    if AdminUserRepository.get_by_username(db, payload.username.strip()) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Пользователь с таким именем уже существует.",
        )
    created = AdminUserRepository.create_user(db, payload)
    return _serialize_user(created)


@router.patch("/{user_id}", response_model=UserResponse)
def update_user(
    user_id: str,
    payload: UserUpdateRequest,
    current_admin: AdminUser = Depends(require_superuser),
    db: Session = Depends(get_db_session),
) -> UserResponse:
    """Обновляет профиль, роль, статус, пароль и перечень доступных пользователю сайтов."""
    target = AdminUserRepository.get_by_id(db, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Пользователь не найден.")

    # Защита от блокировки или понижения последнего активного администратора
    will_lose_admin = target.role == UserRole.ADMIN.value and target.is_active and (
        (payload.role is not None and payload.role != UserRole.ADMIN)
        or (payload.is_active is False)
    )
    if will_lose_admin and AdminUserRepository.count_active_admins(db) <= 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Нельзя отключить или понизить роль последнего активного администратора.",
        )
    if target.id == current_admin.id and payload.is_active is False:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Нельзя отключить собственную учётную запись.",
        )

    updated = AdminUserRepository.update_user(db, target, payload)
    return _serialize_user(updated)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: str,
    current_admin: AdminUser = Depends(require_superuser),
    db: Session = Depends(get_db_session),
) -> Response:
    """Удаляет учётную запись пользователя (кроме собственной и последнего администратора)."""
    target = AdminUserRepository.get_by_id(db, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Пользователь не найден.")
    if target.id == current_admin.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Нельзя удалить собственную учётную запись.",
        )
    if (
        target.role == UserRole.ADMIN.value
        and target.is_active
        and AdminUserRepository.count_active_admins(db) <= 1
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Нельзя удалить последнего активного администратора.",
        )
    AdminUserRepository.delete_user(db, target)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

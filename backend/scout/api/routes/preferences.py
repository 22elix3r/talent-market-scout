"""Profile-scoped preference memory routes backed by LangGraph AsyncPostgresStore."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from scout.api.deps import AuthContext, get_app_db, require_auth
from scout.contracts.api import PreferenceSet, PreferenceUpdateRequest
from scout.storage.database import DatabaseManager
from scout.storage.models import AuditEventRow
from scout.storage.preferences import PreferenceStoreService

router = APIRouter(prefix="/api/v1/preferences", tags=["preferences"])


@router.get("", response_model=PreferenceSet)
async def get_preferences(
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> PreferenceSet:
    service = PreferenceStoreService(db.store)
    return await service.get_preferences(auth.profile.id)


@router.put("", response_model=PreferenceSet)
async def update_preferences(
    body: PreferenceUpdateRequest,
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> PreferenceSet:
    service = PreferenceStoreService(db.store)
    updated = await service.put_preferences(auth.profile.id, body)
    async with db.session() as session:
        session.add(
            AuditEventRow(
                profile_id=auth.profile.id,
                action="preferences_updated",
                detail_json={
                    "remember_currency": updated.remember_currency,
                    "remember_lookback_days": updated.remember_lookback_days,
                    "remember_review_plan": updated.remember_review_plan,
                },
            )
        )
        await session.commit()
    return updated


@router.delete("", response_model=PreferenceSet)
async def reset_preferences(
    auth: AuthContext = Depends(require_auth),
    db: DatabaseManager = Depends(get_app_db),
) -> PreferenceSet:
    service = PreferenceStoreService(db.store)
    cleared = await service.reset_preferences(auth.profile.id)
    async with db.session() as session:
        session.add(
            AuditEventRow(
                profile_id=auth.profile.id,
                action="preferences_reset",
                detail_json={},
            )
        )
        await session.commit()
    return cleared

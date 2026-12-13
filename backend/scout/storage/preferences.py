"""LangGraph Store-backed preference memory per local profile (never stores free-form prompts)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from langgraph.store.base import BaseStore

from scout.contracts.api import PreferenceSet, PreferenceUpdateRequest

PREFERENCES_ITEM_KEY = "defaults"


def preference_namespace(profile_id: str) -> tuple[str, str]:
    """Namespace preferences strictly by profile ID."""
    return ("profiles", profile_id)


class PreferenceStoreService:
    """Reads, updates and resets explicit user preferences via LangGraph BaseStore."""

    def __init__(self, store: BaseStore) -> None:
        self._store = store

    async def get_preferences(self, profile_id: str) -> PreferenceSet:
        item = await self._store.aget(preference_namespace(profile_id), PREFERENCES_ITEM_KEY)
        if item is None or not isinstance(item.value, dict):
            return PreferenceSet()
        return PreferenceSet.model_validate(item.value)

    async def put_preferences(
        self, profile_id: str, update: PreferenceUpdateRequest
    ) -> PreferenceSet:
        now = datetime.now(UTC)
        # Only persist explicitly opted-in preference dimensions; never store free-form prompts
        payload = PreferenceSet(
            remember_currency=update.remember_currency,
            default_currency=update.default_currency if update.remember_currency else None,
            remember_lookback_days=update.remember_lookback_days,
            default_lookback_days=(
                update.default_lookback_days if update.remember_lookback_days else None
            ),
            remember_review_plan=update.remember_review_plan,
            review_plan_before_search=(
                update.review_plan_before_search if update.remember_review_plan else None
            ),
            updated_at_utc=now,
        )
        await self._store.aput(
            preference_namespace(profile_id),
            PREFERENCES_ITEM_KEY,
            payload.model_dump(mode="json"),
        )
        return payload

    async def reset_preferences(self, profile_id: str) -> PreferenceSet:
        await self._store.adelete(preference_namespace(profile_id), PREFERENCES_ITEM_KEY)
        return PreferenceSet()

    @staticmethod
    def resolve_effective_settings(
        explicit_currency: str | None,
        explicit_lookback: int | None,
        explicit_review: bool | None,
        saved: PreferenceSet,
        market_default_currency: str,
        system_default_lookback: int = 30,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Apply strict precedence: explicit request > saved preference > market/system default."""
        applied: dict[str, Any] = {}

        if explicit_currency is not None:
            currency = explicit_currency
            currency_source = "explicit_request"
        elif saved.remember_currency and saved.default_currency is not None:
            currency = saved.default_currency
            currency_source = "saved_preference"
            applied["currency"] = {
                "value": currency,
                "source": "saved_preference",
            }
        else:
            currency = market_default_currency
            currency_source = "market_default"

        if explicit_lookback is not None:
            lookback = explicit_lookback
            lookback_source = "explicit_request"
        elif saved.remember_lookback_days and saved.default_lookback_days is not None:
            lookback = saved.default_lookback_days
            lookback_source = "saved_preference"
            applied["lookback_days"] = {
                "value": lookback,
                "source": "saved_preference",
            }
        else:
            lookback = system_default_lookback
            lookback_source = "system_default"

        if explicit_review is not None:
            review = explicit_review
            review_source = "explicit_request"
        elif saved.remember_review_plan and saved.review_plan_before_search is not None:
            review = saved.review_plan_before_search
            review_source = "saved_preference"
            applied["review_plan_before_search"] = {
                "value": review,
                "source": "saved_preference",
            }
        else:
            review = False
            review_source = "system_default"

        return (
            {
                "currency": currency,
                "currency_source": currency_source,
                "lookback_days": lookback,
                "lookback_source": lookback_source,
                "review_plan_before_search": review,
                "review_source": review_source,
            },
            applied,
        )

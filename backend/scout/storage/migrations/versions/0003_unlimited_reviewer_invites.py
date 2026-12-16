"""Switch active reviewer invitations to unlimited live runs (max_live_runs = 0).

Revision ID: 0003_unlimited_reviewer_invites
Revises: 0002_reviewer_invitations
Create Date: 2026-12-16 18:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0003_unlimited_reviewer_invites"
down_revision: str | None = "0002_reviewer_invitations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "UPDATE reviewer_invites "
        "SET max_live_runs = 0, max_sessions = GREATEST(max_sessions, 200) "
        "WHERE revoked_at IS NULL"
    )
    op.alter_column("reviewer_invites", "max_live_runs", server_default="0")


def downgrade() -> None:
    op.alter_column("reviewer_invites", "max_live_runs", server_default="8")

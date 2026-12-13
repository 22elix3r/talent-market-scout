"""Add reviewer_invites table and profiles.invite_id link for hosted reviewer links.

Revision ID: 0002_reviewer_invitations
Revises: 0001_initial_schema
Create Date: 2026-12-14 01:30:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_reviewer_invitations"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "reviewer_invites",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column(
            "created_by_profile_id",
            sa.String(64),
            sa.ForeignKey(
                "profiles.id",
                ondelete="SET NULL",
                name="fk_reviewer_invites_creator",
            ),
            nullable=True,
        ),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("token_hash", sa.String(128), nullable=False, unique=True),
        sa.Column("max_live_runs", sa.Integer(), nullable=False, server_default="8"),
        sa.Column("live_runs_used", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_sessions", sa.Integer(), nullable=False, server_default="25"),
        sa.Column("sessions_created", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.add_column("profiles", sa.Column("invite_id", sa.String(64), nullable=True))
    op.create_foreign_key(
        "fk_profiles_invite_id",
        "profiles",
        "reviewer_invites",
        ["invite_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_profiles_invite_id", "profiles", ["invite_id"])


def downgrade() -> None:
    op.drop_index("ix_profiles_invite_id", table_name="profiles")
    op.drop_constraint("fk_profiles_invite_id", "profiles", type_="foreignkey")
    op.drop_column("profiles", "invite_id")
    op.drop_table("reviewer_invites")

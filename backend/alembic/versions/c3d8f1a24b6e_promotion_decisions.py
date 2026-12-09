"""promotion decisions: every production-model decision with its validation evidence and reason

Revision ID: c3d8f1a24b6e
Revises: b7c41e2a9d10
Create Date: 2026-12-07 16:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c3d8f1a24b6e"
down_revision: Union[str, Sequence[str], None] = "b7c41e2a9d10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "promotion_decisions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("trigger", sa.String(length=20), nullable=False),
        sa.Column("outcome", sa.String(length=20), nullable=False),
        sa.Column("suite", sa.String(length=40), nullable=True),
        sa.Column("benchmark", sa.String(length=20), nullable=True),
        sa.Column("incumbent_version", sa.String(length=40), nullable=True),
        sa.Column("incumbent_engine", sa.String(length=20), nullable=True),
        sa.Column("challenger_version", sa.String(length=40), nullable=True),
        sa.Column("challenger_engine", sa.String(length=20), nullable=True),
        sa.Column("selected_version", sa.String(length=40), nullable=True),
        sa.Column("margin_wape", sa.Float(), nullable=True),
        sa.Column("require_every_window", sa.Boolean(), nullable=True),
        sa.Column("improvement_wape", sa.Float(), nullable=True),
        sa.Column("validation", sa.JSON(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("actor", sa.String(length=255), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_promotion_decisions_created_at", "promotion_decisions", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_promotion_decisions_created_at", table_name="promotion_decisions")
    op.drop_table("promotion_decisions")

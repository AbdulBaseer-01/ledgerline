"""four-engine architecture: engine/suite/benchmark on model versions, datasets, training jobs

Revision ID: b7c41e2a9d10
Revises: 882ef25df7f3
Create Date: 2026-12-07 10:40:00

Existing model versions are the original single model: they become engine 'baseline'.
Versions trained from the application database (trigger 'api') are business-data
models; the rest were trained on the public benchmark file.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b7c41e2a9d10"
down_revision: Union[str, Sequence[str], None] = "882ef25df7f3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("model_versions") as b:
        b.add_column(sa.Column("engine", sa.String(length=20), nullable=False, server_default="baseline"))
        b.add_column(sa.Column("suite", sa.String(length=40), nullable=True))
        b.add_column(sa.Column("benchmark", sa.String(length=20), nullable=False, server_default="public"))
        b.add_column(sa.Column("dataset_key", sa.String(length=80), nullable=True))
        b.add_column(sa.Column("test_start", sa.Date(), nullable=True))
        b.add_column(sa.Column("test_end", sa.Date(), nullable=True))
        b.create_index("ix_model_versions_engine", ["engine"])
        b.create_index("ix_model_versions_suite", ["suite"])
    op.execute("UPDATE model_versions SET benchmark = 'business', dataset_key = 'business' WHERE trigger = 'api'")
    op.execute("UPDATE model_versions SET dataset_key = 'public' WHERE dataset_key IS NULL")

    op.create_table(
        "datasets",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("synthetic", sa.Boolean(), nullable=False),
        sa.Column("path", sa.Text(), nullable=True),
        sa.Column("seed", sa.Integer(), nullable=True),
        sa.Column("config", sa.JSON(), nullable=True),
        sa.Column("summary", sa.JSON(), nullable=True),
        sa.Column("provenance", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key"),
    )
    op.create_table(
        "training_jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("dataset_key", sa.String(length=80), nullable=False),
        sa.Column("benchmark", sa.String(length=20), nullable=False),
        sa.Column("budget", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("stage", sa.String(length=200), nullable=True),
        sa.Column("progress", sa.Float(), nullable=False),
        sa.Column("suite", sa.String(length=40), nullable=True),
        sa.Column("production", sa.String(length=20), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_training_jobs_status", "training_jobs", ["status"])


def downgrade() -> None:
    op.drop_index("ix_training_jobs_status", table_name="training_jobs")
    op.drop_table("training_jobs")
    op.drop_table("datasets")
    with op.batch_alter_table("model_versions") as b:
        b.drop_index("ix_model_versions_suite")
        b.drop_index("ix_model_versions_engine")
        for c in ("test_end", "test_start", "dataset_key", "benchmark", "suite", "engine"):
            b.drop_column(c)

"""idea_versions.change: human-readable reason a version was created (what-if, challenge).

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("idea_versions", sa.Column("change", sa.String(length=500), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("idea_versions") as batch:
        batch.drop_column("change")

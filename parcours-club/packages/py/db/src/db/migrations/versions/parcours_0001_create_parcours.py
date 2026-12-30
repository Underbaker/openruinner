"""create parcours

Revision ID: parcours_0001
"""

import sqlalchemy as sa
from alembic import op

revision = "parcours_0001"
down_revision = None
branch_labels = ("parcours",)
depends_on = None


def upgrade() -> None:
    op.create_table(
        "parcours",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("source", sa.String(length=30), nullable=False),
        sa.Column("shape", sa.String(length=30), nullable=False),
        sa.Column("distance_m", sa.Float(), nullable=False),
        sa.Column("coordinates", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("parcours")

"""add road segments to parcours

Revision ID: parcours_0002
"""

import sqlalchemy as sa
from alembic import op

revision = "parcours_0002"
down_revision = "parcours_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("parcours", sa.Column("road_segments", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("parcours", "road_segments")

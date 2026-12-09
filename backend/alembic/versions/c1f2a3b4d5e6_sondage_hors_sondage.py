"""Sondage de dates : marque « date fixée hors sondage » (tâche 125).

Revision ID: c1f2a3b4d5e6
Revises: d4e5f6a7b9c0
"""
import sqlalchemy as sa
from alembic import op

revision = "c1f2a3b4d5e6"
down_revision = "d4e5f6a7b9c0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ag_sondages", sa.Column("hors_sondage", sa.Boolean(), nullable=False,
                                           server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("ag_sondages", "hors_sondage")

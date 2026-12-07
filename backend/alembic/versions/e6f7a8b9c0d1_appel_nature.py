"""Nature d'un appel de fonds : « provisions » (sur le budget) ou « travaux » (hors budget, loi n° 65-557, art. 14-2).

La régularisation des charges ne compte que les appels de provisions (services/regularisation.py).

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
"""
import sqlalchemy as sa
from alembic import op

revision = "e6f7a8b9c0d1"
down_revision = "d5e6f7a8b9c0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("appels_fonds") as batch:
        batch.add_column(sa.Column("nature", sa.String(), nullable=False, server_default="provisions"))


def downgrade() -> None:
    with op.batch_alter_table("appels_fonds") as batch:
        batch.drop_column("nature")

"""fonds_travaux_depuis : année de mise en place du fonds de travaux.

Vide (NULL) = comportement historique : la cotisation s'applique à tous les exercices.

Revision ID: 9f3c2a7b1d4e
Revises: c1f2a3b4d5e6
Create Date: 2026-12-12
"""
import sqlalchemy as sa
from alembic import op

revision = "9f3c2a7b1d4e"
down_revision = "c1f2a3b4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("coproprietes", schema=None) as batch_op:
        batch_op.add_column(sa.Column("fonds_travaux_depuis", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("coproprietes", schema=None) as batch_op:
        batch_op.drop_column("fonds_travaux_depuis")

"""Charges récupérables sur le locataire : `mouvements.recuperable_pct` (décret n° 87-713 du 26 août 1987).

NULL : taux par défaut de la catégorie (services/charges_recuperables.py) ; sinon 0 à 100.

Revision ID: c3d4e5f6a7b9
Revises: f7a8b9c0d1e2
"""
import sqlalchemy as sa
from alembic import op

revision = "c3d4e5f6a7b9"
down_revision = "f7a8b9c0d1e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("mouvements") as batch:
        batch.add_column(sa.Column("recuperable_pct", sa.Numeric(5, 2), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("mouvements") as batch:
        batch.drop_column("recuperable_pct")

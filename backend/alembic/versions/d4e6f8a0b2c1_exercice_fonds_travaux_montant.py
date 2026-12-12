"""Cotisation au fonds de travaux votée par exercice (exercices.fonds_travaux_montant).

Montant annuel global voté en AG, réparti aux tantièmes généraux ; il prime sur le taux de la
copropriété pour l'exercice où il est saisi. NULL : comportement précédent (taux × budget voté).

Revision ID: d4e6f8a0b2c1
Revises: 9f3c2a7b1d4e
"""
from alembic import op
import sqlalchemy as sa


revision = "d4e6f8a0b2c1"
down_revision = "9f3c2a7b1d4e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("exercices", sa.Column("fonds_travaux_montant", sa.Numeric(12, 2), nullable=True))


def downgrade() -> None:
    op.drop_column("exercices", "fonds_travaux_montant")

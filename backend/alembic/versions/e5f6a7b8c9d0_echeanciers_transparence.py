"""échéanciers par copropriétaire et transparence des comptes (tâche 150)

- coproprietes.transparence_comptes : « prive » (défaut, comportement des tâches 147 et 148) ou
  « partage » (tableau « Situation de tous les copropriétaires », montants seuls) ;
- table echeanciers_envoyes : journal des envois d'échéanciers (date, destinataire, exercice).

Les copropriétés existantes restent en « prive » (server_default).

Revision ID: e5f6a7b8c9d0
Revises: d1a2b3c4e5f7
Create Date: 2026-12-25
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, Sequence[str], None] = "d1a2b3c4e5f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("coproprietes", schema=None) as batch_op:
        batch_op.add_column(sa.Column("transparence_comptes", sa.String(), nullable=False,
                                      server_default="prive"))
    op.create_table(
        "echeanciers_envoyes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("copropriete_id", sa.Integer(), sa.ForeignKey("coproprietes.id"), nullable=False),
        sa.Column("exercice_id", sa.Integer(), sa.ForeignKey("exercices.id"), nullable=True),
        sa.Column("exercice", sa.Integer(), nullable=False),
        sa.Column("envoye_le", sa.DateTime(), nullable=True),
        sa.Column("personne_id", sa.Integer(), nullable=True),
        sa.Column("nom", sa.String(), nullable=False, server_default=""),
        sa.Column("destinataire", sa.String(), nullable=False, server_default=""),
        sa.Column("voie", sa.String(), nullable=False, server_default="email"),
        sa.Column("statut", sa.String(), nullable=False, server_default="envoye"),
        sa.Column("message", sa.String(), nullable=False, server_default=""),
        sa.Column("avec_situation", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_table("echeanciers_envoyes")
    with op.batch_alter_table("coproprietes", schema=None) as batch_op:
        batch_op.drop_column("transparence_comptes")

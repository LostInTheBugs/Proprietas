"""dates d'émission et d'échéance des appels de provisions, réglables (tâche 151)

- coproprietes.appel_jour_echeance : jour du mois de l'échéance, 1 à 28, défaut 5 ;
- coproprietes.appel_mois_avance : nombre de mois entre le 1er du mois d'émission et le début de période (0 à 3), défaut 1 ;
- coproprietes.appel_nb_defaut : nombre d'appels par an proposé par défaut (1, 2, 4 ou 12), défaut 4.

Les copropriétés existantes prennent les valeurs par défaut (server_default) : 5, 1 et 4 — soit,
pour l'échéance, le 5 du mois, et pour l'émission, le 1er du mois précédant le début de période.

Revision ID: a7c4d2e9f103
Revises: e5f6a7b8c9d0
Create Date: 2026-12-25
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a7c4d2e9f103"
down_revision: Union[str, Sequence[str], None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("coproprietes", schema=None) as batch_op:
        batch_op.add_column(sa.Column("appel_jour_echeance", sa.Integer(), nullable=False,
                                      server_default="5"))
        batch_op.add_column(sa.Column("appel_mois_avance", sa.Integer(), nullable=False,
                                      server_default="1"))
        batch_op.add_column(sa.Column("appel_nb_defaut", sa.Integer(), nullable=False,
                                      server_default="4"))


def downgrade() -> None:
    with op.batch_alter_table("coproprietes", schema=None) as batch_op:
        batch_op.drop_column("appel_nb_defaut")
        batch_op.drop_column("appel_mois_avance")
        batch_op.drop_column("appel_jour_echeance")

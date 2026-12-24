"""plan de règlement : suivi d'un crédit imputé sur les provisions

Tâche 146 : le crédit d'une ligne (montant négatif) est imputé sur les provisions de l'exercice
choisi par des avoirs internes hors banque. `credit_impute` marque la ligne comme imputée ; les
plans existants restent en crédit à imputer (`false`).

Revision ID: d1a2b3c4e5f7
Revises: b7c8d9e0f1a2
Create Date: 2026-12-24
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d1a2b3c4e5f7"
down_revision: Union[str, Sequence[str], None] = "b7c8d9e0f1a2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("plans_reglement_lignes", schema=None) as batch_op:
        batch_op.add_column(sa.Column("credit_impute", sa.Boolean(), nullable=False,
                                      server_default=sa.text("false")))


def downgrade() -> None:
    with op.batch_alter_table("plans_reglement_lignes", schema=None) as batch_op:
        batch_op.drop_column("credit_impute")

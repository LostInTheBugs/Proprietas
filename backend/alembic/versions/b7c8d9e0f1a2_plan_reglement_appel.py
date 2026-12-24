"""plan de règlement : lien d'une ligne vers son appel d'arriérés

Tâche 146 : chaque ligne du plan peut être rattachée à l'appel « arrieres » créé depuis elle
(un seul appel par copropriétaire débiteur). Colonne nullable : les plans existants restent
« non encore appelés ». La colonne `appels_fonds.nature` est une chaîne libre (aucune liste
fermée en base) : la nouvelle nature « arrieres » n'exige aucune migration.

Revision ID: b7c8d9e0f1a2
Revises: e5a71c9b3d20
Create Date: 2026-12-24
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b7c8d9e0f1a2"
down_revision: Union[str, Sequence[str], None] = "e5a71c9b3d20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("plans_reglement_lignes", schema=None) as batch_op:
        batch_op.add_column(sa.Column("appel_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key("fk_plans_reglement_lignes_appel_id", "appels_fonds",
                                    ["appel_id"], ["id"], ondelete="SET NULL")
        batch_op.create_index("ix_plans_reglement_lignes_appel_id", ["appel_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("plans_reglement_lignes", schema=None) as batch_op:
        batch_op.drop_index("ix_plans_reglement_lignes_appel_id")
        batch_op.drop_constraint("fk_plans_reglement_lignes_appel_id", type_="foreignkey")
        batch_op.drop_column("appel_id")

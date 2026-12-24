"""plans de règlement : tables plans_reglement, plans_reglement_lignes, plans_reglement_rappels

Tâche 143 : suivi des sommes dues décidées en AG. Aucune reprise de données : les plans sont
saisis par le syndic.

Revision ID: e5a71c9b3d20
Revises: b3c7e2f1a9d4
Create Date: 2026-12-24
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e5a71c9b3d20"
down_revision: Union[str, Sequence[str], None] = "b3c7e2f1a9d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "plans_reglement",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("copropriete_id", sa.Integer(), sa.ForeignKey("coproprietes.id"), nullable=False),
        sa.Column("libelle", sa.String(), nullable=False),
        sa.Column("resolution_id", sa.Integer(), sa.ForeignKey("resolutions.id", ondelete="SET NULL"), nullable=True),
        sa.Column("date_constat", sa.Date(), nullable=False),
        sa.Column("echeance", sa.Date(), nullable=False),
        sa.Column("statut", sa.String(), nullable=False, server_default="actif"),
        sa.Column("rappel_periodicite_mois", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rappel_destinataires", sa.String(), nullable=False, server_default="tous"),
        sa.Column("rappel_j30", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("rappel_lendemain", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("cree_le", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_plans_reglement_copropriete_id", "plans_reglement", ["copropriete_id"])

    op.create_table(
        "plans_reglement_lignes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("plan_id", sa.Integer(), sa.ForeignKey("plans_reglement.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lot_id", sa.Integer(), sa.ForeignKey("lots.id"), nullable=False),
        sa.Column("personne_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("montant_du", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("echeance", sa.Date(), nullable=True),
        sa.Column("rappel_actif", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.create_index("ix_plans_reglement_lignes_plan_id", "plans_reglement_lignes", ["plan_id"])

    op.create_table(
        "plans_reglement_rappels",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("plan_id", sa.Integer(), sa.ForeignKey("plans_reglement.id", ondelete="CASCADE"), nullable=False),
        sa.Column("ligne_id", sa.Integer(), sa.ForeignKey("plans_reglement_lignes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("personne_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("email", sa.String(), nullable=True),
        sa.Column("type", sa.String(), nullable=False, server_default="manuel"),
        sa.Column("jour", sa.Date(), nullable=False),
        sa.Column("date_envoi", sa.DateTime(), nullable=False),
        sa.Column("statut", sa.String(), nullable=False, server_default="envoye"),
        sa.Column("reste", sa.Numeric(12, 2), nullable=True, server_default="0"),
        sa.Column("message", sa.Text(), nullable=True),
    )
    op.create_index("ix_plans_reglement_rappels_plan_id", "plans_reglement_rappels", ["plan_id"])
    op.create_index("ix_plans_reglement_rappels_ligne_id", "plans_reglement_rappels", ["ligne_id"])


def downgrade() -> None:
    op.drop_index("ix_plans_reglement_rappels_ligne_id", table_name="plans_reglement_rappels")
    op.drop_index("ix_plans_reglement_rappels_plan_id", table_name="plans_reglement_rappels")
    op.drop_table("plans_reglement_rappels")
    op.drop_index("ix_plans_reglement_lignes_plan_id", table_name="plans_reglement_lignes")
    op.drop_table("plans_reglement_lignes")
    op.drop_index("ix_plans_reglement_copropriete_id", table_name="plans_reglement")
    op.drop_table("plans_reglement")

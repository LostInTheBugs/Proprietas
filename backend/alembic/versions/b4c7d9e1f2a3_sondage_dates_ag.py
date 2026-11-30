"""Sondage de dates à la création d'une AG.

- `ags.date` devient nullable et `ags.mode_date` distingue « fixe » et « sondage » ;
- nouvelles tables `ag_sondages`, `ag_sondage_propositions`, `ag_sondage_creneaux`, `ag_sondage_reponses` ;
- l'ancien sondage (`ag_creneaux` / `ag_creneau_votes`) est supprimé : aucune donnée à reprendre
  (décision de Fred pour la tâche 112).

Les AG existantes restent en date fixe : leur `date` est inchangée et `mode_date` vaut « fixe ».

Revision ID: b4c7d9e1f2a3
Revises: 7a8b9c0d1e2f
"""
import sqlalchemy as sa
from alembic import op

revision = "b4c7d9e1f2a3"
down_revision = "7a8b9c0d1e2f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("ags") as batch:
        batch.add_column(sa.Column("mode_date", sa.String(length=16), nullable=False, server_default="fixe"))
        batch.alter_column("date", existing_type=sa.Date(), nullable=True)

    op.create_table(
        "ag_sondages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ag_id", sa.Integer(), sa.ForeignKey("ags.id", ondelete="CASCADE"), nullable=False),
        sa.Column("date_limite", sa.DateTime(), nullable=False),
        sa.Column("statut", sa.String(), nullable=False, server_default="ouvert"),
        sa.Column("creneau_retenu_id", sa.Integer(), nullable=True),
        sa.Column("cree_le", sa.DateTime(), nullable=False),
        sa.Column("valide_le", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("ag_id", name="uq_ag_sondages_ag"),
    )
    op.create_table(
        "ag_sondage_propositions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sondage_id", sa.Integer(), sa.ForeignKey("ag_sondages.id", ondelete="CASCADE"), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("heure_debut", sa.String(length=5), nullable=False),
        sa.Column("heure_fin", sa.String(length=5), nullable=False),
        sa.Column("ordre", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("sondage_id", "date", "heure_debut", "heure_fin",
                            name="uq_ag_sondage_propositions_plage"),
    )
    op.create_index("ix_ag_sondage_propositions_sondage_id", "ag_sondage_propositions", ["sondage_id"])
    op.create_table(
        "ag_sondage_creneaux",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("proposition_id", sa.Integer(),
                  sa.ForeignKey("ag_sondage_propositions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("debut", sa.DateTime(), nullable=False),
        sa.Column("fin", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("proposition_id", "debut", name="uq_ag_sondage_creneaux_debut"),
    )
    op.create_index("ix_ag_sondage_creneaux_proposition_id", "ag_sondage_creneaux", ["proposition_id"])
    op.create_table(
        "ag_sondage_reponses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("creneau_id", sa.Integer(), sa.ForeignKey("ag_sondage_creneaux.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("personne_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("repondu_le", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("creneau_id", "personne_id", name="uq_ag_sondage_reponses_creneau_personne"),
    )
    op.create_index("ix_ag_sondage_reponses_creneau_id", "ag_sondage_reponses", ["creneau_id"])
    op.create_index("ix_ag_sondage_reponses_personne_id", "ag_sondage_reponses", ["personne_id"])

    # Ancien sondage : aucune donnée à garder (décision de Fred).
    op.drop_table("ag_creneau_votes")
    op.drop_table("ag_creneaux")


def downgrade() -> None:
    conn = op.get_bind()
    sans_date = conn.execute(sa.text("SELECT COUNT(*) FROM ags WHERE date IS NULL")).scalar()
    if sans_date:
        raise RuntimeError(f"{sans_date} AG sans date : fixez leur date avant de rétrograder la base "
                           "(un sondage validé renseigne la date).")

    op.create_table(
        "ag_creneaux",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ag_id", sa.Integer(), sa.ForeignKey("ags.id"), nullable=False),
        sa.Column("debut", sa.DateTime(), nullable=False),
        sa.Column("fin", sa.DateTime(), nullable=True),
    )
    op.create_table(
        "ag_creneau_votes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("creneau_id", sa.Integer(), sa.ForeignKey("ag_creneaux.id"), nullable=False),
        sa.Column("lot_id", sa.Integer(), sa.ForeignKey("lots.id"), nullable=False),
        sa.Column("dispo", sa.Boolean(), nullable=True),
    )

    op.drop_index("ix_ag_sondage_reponses_personne_id", table_name="ag_sondage_reponses")
    op.drop_index("ix_ag_sondage_reponses_creneau_id", table_name="ag_sondage_reponses")
    op.drop_table("ag_sondage_reponses")
    op.drop_index("ix_ag_sondage_creneaux_proposition_id", table_name="ag_sondage_creneaux")
    op.drop_table("ag_sondage_creneaux")
    op.drop_index("ix_ag_sondage_propositions_sondage_id", table_name="ag_sondage_propositions")
    op.drop_table("ag_sondage_propositions")
    op.drop_table("ag_sondages")

    with op.batch_alter_table("ags") as batch:
        batch.alter_column("date", existing_type=sa.Date(), nullable=False)
    with op.batch_alter_table("ags") as batch:
        batch.drop_column("mode_date")

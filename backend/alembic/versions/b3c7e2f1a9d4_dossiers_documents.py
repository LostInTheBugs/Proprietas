"""dossiers de rangement des documents : table dossiers_documents, documents.dossier_id

Crée la table dossiers_documents (arbre libre : parent_id, ordre), ajoute documents.dossier_id,
crée les 8 dossiers par défaut de chaque copropriété existante et range les documents existants
selon leur catégorie (CORRESPONDANCE ci-dessous ; catégorie inconnue → Divers). La catégorie du
document est conservée.

Revision ID: b3c7e2f1a9d4
Revises: a135b7c2d9e4
Create Date: 2026-12-23
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b3c7e2f1a9d4"
down_revision: Union[str, Sequence[str], None] = "a135b7c2d9e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# Copie de app/services/dossiers.py (la migration ne dépend pas du code applicatif).
DOSSIERS_DEFAUT = ("Assemblées", "Comptabilité", "Contrats", "Devis et factures",
                   "Diagnostics", "Règlement de copropriété", "Travaux", "Divers")
CORRESPONDANCE = {
    "pv": "Assemblées", "convocation": "Assemblées",
    "facture": "Devis et factures", "devis": "Devis et factures",
    "contrat": "Contrats", "assurance": "Contrats",
    "diagnostic": "Diagnostics", "autre": "Divers",
}
DIVERS = "Divers"

dossiers = sa.Table(
    "dossiers_documents", sa.MetaData(),
    sa.Column("id", sa.Integer, primary_key=True),
    sa.Column("copropriete_id", sa.Integer),
    sa.Column("nom", sa.String),
    sa.Column("parent_id", sa.Integer),
    sa.Column("ordre", sa.Integer),
)


def upgrade() -> None:
    op.create_table(
        "dossiers_documents",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("copropriete_id", sa.Integer(), sa.ForeignKey("coproprietes.id"), nullable=False),
        sa.Column("nom", sa.String(), nullable=False),
        sa.Column("parent_id", sa.Integer(), sa.ForeignKey("dossiers_documents.id"), nullable=True),
        sa.Column("ordre", sa.Integer(), nullable=False, server_default="0"),
    )
    with op.batch_alter_table("documents", schema=None) as batch_op:
        batch_op.add_column(sa.Column("dossier_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key("fk_documents_dossier_id", "dossiers_documents", ["dossier_id"], ["id"])

    bind = op.get_bind()
    for (copro_id,) in bind.execute(sa.text("select id from coproprietes order by id")).fetchall():
        ids = {}
        for i, nom in enumerate(DOSSIERS_DEFAUT, 1):
            res = bind.execute(dossiers.insert().values(copropriete_id=copro_id, nom=nom, parent_id=None, ordre=i))
            ids[nom] = res.inserted_primary_key[0]
        for doc_id, categorie in bind.execute(
                sa.text("select id, categorie from documents where copropriete_id = :c"),
                {"c": copro_id}).fetchall():
            nom = CORRESPONDANCE.get((categorie or "").strip(), DIVERS)
            bind.execute(sa.text("update documents set dossier_id = :d where id = :i"),
                         {"d": ids[nom], "i": doc_id})


def downgrade() -> None:
    with op.batch_alter_table("documents", schema=None) as batch_op:
        batch_op.drop_constraint("fk_documents_dossier_id", type_="foreignkey")
        batch_op.drop_column("dossier_id")
    op.drop_table("dossiers_documents")

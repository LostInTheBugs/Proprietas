"""Comptes bancaires de la copropriété : compte du syndicat et compte du fonds de travaux (tâche 153).

Loi 65-557, art. 14-2-1 : les cotisations au fonds de travaux sont versées sur un compte bancaire
séparé, rémunéré, au nom du syndicat. L'IBAN unique existant (`coproprietes.compte_bancaire_separe`)
reste EN PLACE comme IBAN du compte du syndicat : aucune donnée n'est copiée ni perdue. Colonnes
neuves : titulaire, banque et BIC du compte du syndicat ; titulaire, banque, IBAN, BIC, type et mode
de versement du compte du fonds de travaux ; date de dernière modification d'un IBAN ou d'un BIC.
Le retour arrière supprime ces colonnes ; `compte_bancaire_separe` et son contenu restent intacts.
"""
from alembic import op
import sqlalchemy as sa

revision = "b153c0f1a2d3"
down_revision = "a7c4d2e9f103"
branch_labels = None
depends_on = None

COLONNES = (
    ("compte_syndicat_titulaire", sa.String()),
    ("compte_syndicat_banque", sa.String()),
    ("compte_syndicat_bic", sa.String()),
    ("fonds_travaux_titulaire", sa.String()),
    ("fonds_travaux_banque", sa.String()),
    ("fonds_travaux_iban", sa.String()),
    ("fonds_travaux_bic", sa.String()),
    ("fonds_travaux_type", sa.String()),
    ("fonds_travaux_versement", sa.String()),
    ("compte_bancaire_modifie_le", sa.DateTime()),
)


def upgrade() -> None:
    for nom, type_ in COLONNES:
        op.add_column("coproprietes", sa.Column(nom, type_, nullable=True))


def downgrade() -> None:
    for nom, _ in reversed(COLONNES):
        op.drop_column("coproprietes", nom)

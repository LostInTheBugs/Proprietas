"""Nullabilité : colonnes qui ne doivent jamais être vides (tâche 162, audit 157 constat 2).

Une colonne NULLABLE sans valeur par défaut, restée NULL sur une ligne existante (migration
antérieure, import d'une ancienne sauvegarde, SQL direct), faisait échouer la sérialisation d'un
champ non optionnel d'un schéma `*Out` : ResponseValidationError → 500 sur toute la route.

Les colonnes texte et booléennes sans enjeu de calcul gardent leur lecture tolérante (schémas de
lecture dérivés de `SortieToleree`). Celles ci-dessous ne doivent jamais être vides — montants,
quantités, booléens d'état, rôle, voix, date du journal : les NULL existants sont remplis avec la
valeur par défaut du modèle, la colonne reçoit son `server_default` et devient NOT NULL. Le NULL
ne peut plus revenir par un INSERT qui omet la colonne.

Le downgrade rend la colonne nullable et retire le server_default ; les valeurs remplies ne sont
pas défaites (on ne sait pas lesquelles étaient NULL avant la migration).
"""
from alembic import op
import sqlalchemy as sa

revision = "d4b6f8a2c1e3"
down_revision = "c3f1a8d2e6b4"
branch_labels = None
depends_on = None

# (table, colonne, type, valeur de remplissage SQL, server_default)
COLONNES = [
    ("appels_lots", "montant_charges", sa.Numeric(12, 2), "0", "0"),
    ("appels_lots", "montant_fonds_travaux", sa.Numeric(12, 2), "0", "0"),
    ("appels_fonds", "inclut_fonds_travaux", sa.Boolean(), "false", sa.text("false")),
    ("ags", "convocation_envoyee", sa.Boolean(), "false", sa.text("false")),
    ("ags", "rappel_jours", sa.Integer(), "21", "21"),
    ("audit_logs", "created_at", sa.DateTime(), "CURRENT_TIMESTAMP", sa.text("CURRENT_TIMESTAMP")),
    ("budget_lines", "montant", sa.Numeric(12, 2), "0", "0"),
    ("carnet_entretien", "cout", sa.Numeric(12, 2), "0", "0"),
    ("contrats", "montant", sa.Numeric(12, 2), "0", "0"),
    ("contrats", "renouvellement_auto", sa.Boolean(), "false", sa.text("false")),
    ("coproprietes", "fonds_travaux_actif", sa.Boolean(), "true", sa.text("true")),
    ("coproprietes", "fonds_travaux_taux_pct", sa.Numeric(7, 4), "5", "5"),
    ("coproprietes", "smtp_port", sa.Integer(), "587", "587"),
    ("coproprietes", "relance_auto", sa.Boolean(), "false", sa.text("false")),
    ("coproprietes", "relance_jour", sa.Integer(), "1", "1"),
    ("coproprietes", "relance_minimum", sa.Numeric(12, 2), "0", "0"),
    ("exercices", "cloture", sa.Boolean(), "false", sa.text("false")),
    ("lots", "tantiemes", sa.Integer(), "0", "0"),
    ("mouvements", "montant", sa.Numeric(12, 2), "0", "0"),
    ("travaux", "montant", sa.Numeric(12, 2), "0", "0"),
    ("users", "role", sa.String(), "'membre'", "membre"),
    ("votes", "voix", sa.String(), "'null'", "null"),
]


def upgrade() -> None:
    for table, colonne, _type, remplissage, _srv in COLONNES:
        op.execute(sa.text(
            f'UPDATE "{table}" SET "{colonne}" = {remplissage} WHERE "{colonne}" IS NULL'))
    for table in dict.fromkeys(t for t, *_ in COLONNES):
        with op.batch_alter_table(table) as batch:
            for t, colonne, type_, _remplissage, srv in COLONNES:
                if t == table:
                    batch.alter_column(colonne, existing_type=type_, nullable=False,
                                       server_default=srv)


def downgrade() -> None:
    for table in dict.fromkeys(t for t, *_ in COLONNES):
        with op.batch_alter_table(table) as batch:
            for t, colonne, type_, _remplissage, _srv in COLONNES:
                if t == table:
                    batch.alter_column(colonne, existing_type=type_, nullable=True,
                                       server_default=None)

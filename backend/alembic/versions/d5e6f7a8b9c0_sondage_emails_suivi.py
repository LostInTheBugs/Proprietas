"""Suivi des e-mails du sondage de dates (tâche 115).

- `ag_sondages.invitation_envoyee_le` : date du dernier envoi de l'invitation aux copropriétaires ;
- `ag_sondages.relance_envoyee_le` : date de la dernière relance aux non-répondants ;
- `ag_sondages.rappel_syndic_envoye_le` : rappel automatique au syndic, une seule fois par sondage.

Revision ID: d5e6f7a8b9c0
Revises: c113e4f5a6b7
"""
import sqlalchemy as sa
from alembic import op

revision = "d5e6f7a8b9c0"
down_revision = "c113e4f5a6b7"
branch_labels = None
depends_on = None

COLONNES = ("invitation_envoyee_le", "relance_envoyee_le", "rappel_syndic_envoye_le")


def upgrade() -> None:
    with op.batch_alter_table("ag_sondages") as batch:
        for nom in COLONNES:
            batch.add_column(sa.Column(nom, sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("ag_sondages") as batch:
        for nom in reversed(COLONNES):
            batch.drop_column(nom)

"""Relance automatique du sondage de dates 48 h avant la date limite : `ag_sondages.relance_auto_envoyee_le`.

Une seule relance automatique par date limite ; repousser la date limite remet la colonne à vide.

Revision ID: f7a8b9c0d1e2
Revises: e6f7a8b9c0d1
"""
import sqlalchemy as sa
from alembic import op

revision = "f7a8b9c0d1e2"
down_revision = "e6f7a8b9c0d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("ag_sondages") as batch:
        batch.add_column(sa.Column("relance_auto_envoyee_le", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("ag_sondages") as batch:
        batch.drop_column("relance_auto_envoyee_le")

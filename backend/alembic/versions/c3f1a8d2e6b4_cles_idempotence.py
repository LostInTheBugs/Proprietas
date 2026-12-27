"""cles_idempotence : réponses mémorisées sous l'en-tête Idempotency-Key (tâche 160)

Une ligne par clé reçue : copropriété, portée (transfert, paiement, mouvement, echeanciers),
clé, réponse JSON et date de création. La clé et sa réponse valent 24 h ; la même clé revenue
renvoie la réponse enregistrée sans créer de doublon.

Downgrade : la table est supprimée (les réponses mémorisées ne sont que des répétitions de ce
qui est déjà en base).

Revision ID: c3f1a8d2e6b4
Revises: e4b7c2a9d1f6
Create Date: 2026-12-26
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c3f1a8d2e6b4"
down_revision: Union[str, Sequence[str], None] = "e4b7c2a9d1f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "cles_idempotence",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("copropriete_id", sa.Integer(), sa.ForeignKey("coproprietes.id"), nullable=False),
        sa.Column("portee", sa.String(), nullable=False, server_default=""),
        sa.Column("cle", sa.String(), nullable=False),
        sa.Column("reponse", sa.Text(), nullable=False, server_default=""),
        sa.Column("cree_le", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.UniqueConstraint("copropriete_id", "portee", "cle", name="uq_cles_idempotence"),
    )


def downgrade() -> None:
    op.drop_table("cles_idempotence")
